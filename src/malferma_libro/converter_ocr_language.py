"""Offline, per-book model selection for scans. No extra page rendering."""

import os
import re
import subprocess
import tempfile

from .native_process import run_native_command
from .speech import detect_language
from .tasks import check_cancel

_CODES = {
    "am": "amh", "ar": "ara", "bg": "bul", "ca": "cat", "cs": "ces", "de": "deu",
    "el": "ell", "en": "eng", "es": "spa", "et": "est", "fa": "fas", "fr": "fra",
    "he": "heb", "hi": "hin", "hr": "hrv", "hu": "hun", "it": "ita", "ja": "jpn",
    "ko": "kor", "la": "lat", "lt": "lit", "lv": "lav", "nl": "nld", "pl": "pol",
    "pt": "por", "ro": "ron", "ru": "rus", "sk": "slk", "sl": "slv", "sq": "sqi",
    "sr": "srp", "sv": "swe", "tr": "tur", "uk": "ukr", "zh": "chi_sim", "be": "bel",
    "da": "dan", "fi": "fin", "no": "nor", "vi": "vie", "th": "tha",
}
_SCRIPTS = {
    "Latin": "eng deu fra spa ita por nld pol ces tur hun ron lat cat dan est fin hrv lit lav nor slk slv sqi swe vie",
    "Cyrillic": "rus ukr bul bel srp kaz mkd",
    "Arabic": "ara fas urd",
    "Greek": "ell grc",
    "Hebrew": "heb",
    "Han": "chi_sim chi_tra jpn",
    "Japanese": "jpn",
    "Hiragana": "jpn",
    "Katakana": "jpn",
    "Hangul": "kor",
    "Devanagari": "hin mar nep san",
    "Thai": "tha",
    "Ethiopic": "amh",
}


def model_code(language):
    parts = language.lower().split("-")
    if parts[0] == "zh" and {"hant", "hk", "tw", "mo"}.intersection(parts):
        return "chi_tra"
    if parts[0] in ("und", "mul", "zxx"):
        return ""
    return _CODES.get(parts[0], parts[0] if len(parts[0]) == 3 else "")


def _probe(engine, args, timeout):
    with tempfile.TemporaryFile() as output:
        run_native_command(
            [engine, *args], timeout=timeout, check=True, stdout=output,
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=dict(os.environ, OMP_THREAD_LIMIT="2", LC_ALL="C"),
        )
        output.seek(0)
        return output.read(128000).decode("utf-8", "replace")


def _script(engine, path):
    try:
        data = _probe(engine, [str(path), "stdout", "-l", "osd", "--psm", "0"], 12)
    except (OSError, subprocess.SubprocessError):
        return ""
    script = re.search(r"^Script: (\w+)", data, re.MULTILINE)
    confidence = re.search(r"^Script confidence: (\d+(?:\.\d+)?)", data, re.MULTILINE)
    if script and confidence and float(confidence[1]) >= 5:
        return script[1]
    return ""


class AutoLanguage:
    """Probe lazily, once per book. Retain alternatives for mixed-language text."""

    def __init__(self, language):
        self.declared = model_code(language)
        self.hint = ""
        self.models = None
        self.osd_attempts = 0
        self.available = set()
        self.used = []
        self.failure = ""

    def observe(self, text):
        if self.declared or self.hint or not text:
            return
        sample = text[:4000]
        if sum(c.isalpha() for c in sample) >= 32:
            self.hint = model_code(detect_language(sample) or "")

    def choose(self, engine, path, cancel):
        check_cancel(cancel)
        if self.models is None:
            self.models = []
            if not engine:
                return ""
            try:
                lines = _probe(engine, ["--list-langs"], 6).splitlines()
            except (OSError, subprocess.SubprocessError):
                return ""
            check_cancel(cancel)
            self.available = {s for s in lines if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{1,60}", s)}
            if "osd" in self.available:
                self.osd_attempts = 2  # A blank cover need not decide the whole book.
            self.available -= {"osd", "equ", "auto"}
            if self.declared:
                if self.declared in self.available:
                    self.models = [self.declared]
            else:
                candidates = ["eng", "rus", "deu", "ukr", *sorted(self.available)]
                self.models = list(dict.fromkeys(m for m in candidates if m in self.available))[:3]
        if self.models and not self.declared:
            if self.hint in self.available:
                self.models = [self.hint, *(m for m in self.models if m != self.hint)][:3]
            elif self.osd_attempts:
                self.osd_attempts -= 1
                script = _script(engine, path)
                check_cancel(cancel)
                if script in _SCRIPTS:
                    self.osd_attempts = 0
                    self.models = [m for m in _SCRIPTS[script].split() if m in self.available][:3]
                    # Keep a second alphabet for bilingual passages only after
                    # confirming that the dominant script can be read.
                    if self.models and len(self.models) < 3:
                        extra = "rus" if script == "Latin" else "eng"
                        if extra in self.available and extra not in self.models:
                            self.models.append(extra)
        return "+".join(self.models)

    def record(self, language):
        for model in language.split("+"):
            if model and model not in self.used:
                self.used.append(model)
