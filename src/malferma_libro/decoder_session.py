"""Serialized, cancellable access to persistent isolated document decoders."""
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time

from .i18n import _
from .native_process import check_native_cancel


class Session:
    def __init__(self, *, pdf=False):
        self.pdf = pdf
        self.lock = threading.Lock()
        self.process = self.channel = None
        self.unavailable = False
        self.connected = False

    def close(self):
        self.connected = False
        if self.channel is not None:
            self.channel.close()
            self.channel = None
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process = None

    def __del__(self):
        self.close()

    def checkpoint(self):
        check_native_cancel()
        if time.monotonic() > self.deadline:
            raise TimeoutError

    def transfer(self, data, receive=False):
        view = memoryview(data)
        while view:
            self.checkpoint()
            try:
                n = self.channel.recv_into(view) if receive else self.channel.send(view)
            except socket.timeout:
                continue
            if not n:
                raise EOFError
            view = view[n:]

    def read(self, length):
        data = bytearray(length)
        self.transfer(data, True)
        return bytes(data)

    def launch(self):
        """Start the interpreter only. No path, password or content is sent."""
        worker = "pdf_links_worker.py" if self.pdf else "djvu_worker.py"
        self.channel, child = socket.socketpair()
        self.channel.settimeout(.05)
        # DjVu needs only the standard library. The PDF worker needs GI
        # and Cairo from the platform's site packages.
        with child:
            self.process = subprocess.Popen(
                [sys.executable, "-I" if self.pdf else "-IS",
                 str(Path(__file__).with_name("native_limits.py")), "--worker", worker],
                stdin=child, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/")

    def start(self, document):
        # Overlap interpreter startup with DjVu input validation. The child
        # still receives nothing until the entire container has passed.
        if self.channel is None:
            self.launch()
        if self.pdf:
            data = json.dumps([str(document.path), document._password]).encode()
        else:
            from .djvu import MAX_FILE_BYTES, _validate_container
            with document.path.open('rb') as stream:
                data = stream.read(min(document._file_size, MAX_FILE_BYTES) + 1)
            if len(data) != document._file_size or len(data) > MAX_FILE_BYTES:
                raise ValueError
            _validate_container(data)
        if self.read(1) != b'+':
            self.unavailable = True
            self.close()
            return
        self.transfer(struct.pack('!I', len(data)))
        self.transfer(data)
        count, = struct.unpack('!I', self.read(4))
        if not 1 <= count <= 10000 or count != getattr(document, "page_count", count):
            raise ValueError
        self.count = count
        self.connected = True

    def request(self, document, op, index, limit, width=0, height=0):
        if self.pdf:
            from .pdf import PROCESS_TIMEOUT, PdfError as DecoderError
        else:
            from .djvu import PROCESS_TIMEOUT, DjvuError as DecoderError
        while not self.lock.acquire(timeout=.05):
            check_native_cancel()
        try:
            check_native_cancel()
            self.deadline = time.monotonic() + PROCESS_TIMEOUT
            if not self.unavailable and not self.connected:
                self.start(document)
            if self.unavailable:
                return None
            if op == b'C':
                return self.count
            self.transfer(struct.pack('!cIII', op, index, width, height))
            size, = struct.unpack('!I', self.read(4))
            if size > limit or (op in (b'S', b'R') and size != limit):
                raise ValueError
            return self.read(size)
        except TimeoutError as error:
            self.close()
            raise DecoderError(_("PDF processing timed out") if self.pdf else _("DjVu processing timed out")) from error
        except (EOFError, OSError, ValueError) as error:
            self.close()
            message = (_("The PDF processor produced an invalid image") if self.pdf else
                       _("Could not read the DjVu: the file is damaged or has an unsupported structure"))
            raise DecoderError(message) from error
        except BaseException:
            self.close()
            raise
        finally:
            self.lock.release()
