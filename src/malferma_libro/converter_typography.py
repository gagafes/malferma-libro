"""Conservative typography for visible text. Keep every Unicode offset stable."""

import re

_RUSSIAN = re.compile("[а-яё]", re.I)
_LITERAL = re.compile(r"https?://\S+|www\.\S+|`[^`\n]*`|(?<!\S)\S+@\S+", re.I)
_SPACE = re.compile(
    r"(\b(?:в|во|к|ко|с|со|у|о|об|от|до|на|по|из|за|и|а|не)|№|—) (?=[а-яё0-9«])"
    r"|(?-i:\b[А-ЯЁ]\. (?=[А-ЯЁ]))|(\b\d+) (?=(?:км|см|мм|м|кг|г|мл|л|ч|мин|%)($|[^\w]))"
    r"|(?<=\S) (?=— )",
    re.I,
)
_ATTRIBUTION = re.compile(r"[—–] (?:[А-ЯЁ]\. *){1,2}[А-ЯЁ][а-яё-]+")


def _prose(text):
    # Commit replacements only for balanced pairs. A trailing inch sign
    # without an opening quote, for instance, must stay untouched.
    if '"' in text and text.count('"') % 2 == 0:
        chars = list(text)
        stack = []
        for match in re.finditer('"', text):
            i = match.start()
            if (
                (not i or text[i - 1] in " \n(«—:")
                and i + 1 < len(text)
                and text[i + 1].isalpha()
            ):
                stack.append(i)
            elif (
                stack
                and i
                and not text[i - 1].isspace()
                and (i + 1 == len(text) or text[i + 1] in ' \n.,!?:;…)"»')
            ):
                start = stack.pop()
                chars[start], chars[i] = "„“" if stack else "«»"
        text = "".join(chars)
    text = re.sub(r"(?<=[а-яё».,!?]) - (?=[а-яё«])", " — ", text, flags=re.I)
    if not re.search(r"(?m)^- [^\n]+\.\n- ", text):
        text = re.sub(r"^- (?=[А-ЯЁ«][^\n]*[.!?…])", "— ", text, flags=re.M)
    return _SPACE.sub(lambda m: m[0][:-1] + "\xa0", text)


def typography(text, language):
    if language.lower().split("-")[0] not in ("ru", "und", "") or not _RUSSIAN.search(
        text
    ):
        return text
    if re.search(r"\b\w +[-+] +\w\b|\s=\s", text):
        return text
    parts = []
    pos = 0
    for literal in _LITERAL.finditer(text):
        parts.extend((_prose(text[pos : literal.start()]), literal[0]))
        pos = literal.end()
    return "".join(parts) + _prose(text[pos:])


def literary_kind(text):
    """Infer only short, strongly marked blocks without explicit markup."""
    if "\n" not in text or len(text) > 1600:
        return None
    lines = text.split("\n")
    if (
        len(lines) == 2
        and lines[0].startswith(("«", '"'))
        and lines[0].endswith(("»", '"'))
        and _ATTRIBUTION.fullmatch(lines[1])
    ):
        return "epigraph"
    if (
        len(lines) >= 3
        and all(
            0 < len(s) <= 42
            and s[0].isupper()
            and " " in s
            and not re.search(r"[\d|=\t]|://", s)
            for s in lines
        )
        and any(s.endswith((",", ";")) for s in lines)
    ):
        return "stanza"
    return None
