"""Private DjVuLibre stream decoder. One bounded process per active document.

The worker never receives a filename. Only stream zero is supplied, even if a
malformed document asks for external resources. No GTK state crosses the socket.
"""
import ctypes as c
import socket
import struct

P, I, U, S = c.c_void_p, c.c_int, c.c_uint, c.c_char_p
JOB_OK, DUMMY = 2, 2


class Rect(c.Structure):
    _fields_ = [('x', I), ('y', I), ('w', U), ('h', U)]


class Info(c.Structure):
    _fields_ = [(name, I) for name in ('width', 'height', 'dpi', 'rotation', 'version')]


class FileInfo(c.Structure):
    _fields_ = [('kind', c.c_char), ('number', I), ('size', I), ('identifier', S), ('name', S), ('title', S)]


def library():
    lib = c.CDLL("libdjvulibre.so.21")
    signatures = {
        'context_create': (P, S), 'context_release': (None, P),
        'message_wait': (P, P), 'message_peek': (P, P), 'message_pop': (None, P),
        'document_create': (P, P, S, I), 'document_job': (P, P),
        'stream_write': (None, P, I, S, c.c_ulong), 'stream_close': (None, P, I, I),
        'document_get_pagenum': (I, P), 'document_get_filenum': (I, P),
        'document_get_fileinfo_imp': (I, P, I, c.POINTER(FileInfo), U),
        'document_get_pageinfo_imp': (I, P, I, c.POINTER(Info), U),
        'document_get_pagetext': (P, P, I, S), 'document_get_pageanno': (P, P, I),
        'miniexp_release': (None, P, P),
        'page_create_by_pageno': (P, P, I), 'page_job': (P, P),
        'job_status': (I, P), 'job_release': (None, P),
        'format_create': (P, I, I, P), 'format_set_row_order': (None, P, I),
        'format_release': (None, P),
        'page_render': (I, P, I, c.POINTER(Rect), c.POINTER(Rect), P, c.c_ulong, P),
    }
    for name, signature in signatures.items():
        fn = getattr(lib, 'ddjvu_' + name)
        fn.restype, fn.argtypes = signature[0], signature[1:]
    lib.miniexp_nth.restype, lib.miniexp_nth.argtypes = P, [I, P]
    lib.miniexp_pname.restype, lib.miniexp_pname.argtypes = P, [P, I]
    lib.miniexp_to_str.restype, lib.miniexp_to_str.argtypes = S, [P]
    return lib


class Decoder:
    def __init__(self, lib, ctx, data):
        self.lib = lib
        self.pending = None
        self.ctx = ctx
        self.doc = lib.ddjvu_document_create(self.ctx, None, 0)
        if not self.doc:
            raise ValueError
        lib.ddjvu_stream_write(self.doc, 0, data, len(data))
        lib.ddjvu_stream_close(self.doc, 0, 0)
        self.wait(lib.ddjvu_job_status, lib.ddjvu_document_job(self.doc))
        self.count = lib.ddjvu_document_get_pagenum(self.doc)
        self.fmt = lib.ddjvu_format_create(1, 0, None)  # DDJVU_FORMAT_RGB24
        if not self.fmt:
            raise ValueError
        lib.ddjvu_format_set_row_order(self.fmt, 1)

    def release_pending(self):
        if self.pending is not None:
            _, page = self.pending
            self.lib.ddjvu_job_release(self.lib.ddjvu_page_job(page))
            self.pending = None

    def close(self):
        self.release_pending()
        self.lib.ddjvu_format_release(self.fmt)
        self.lib.ddjvu_job_release(self.lib.ddjvu_document_job(self.doc))
        self.lib.ddjvu_context_release(self.ctx)

    def messages(self):
        self.lib.ddjvu_message_wait(self.ctx)
        while self.lib.ddjvu_message_peek(self.ctx):
            self.lib.ddjvu_message_pop(self.ctx)

    def wait(self, fn, *args):
        while (status := fn(*args)) < JOB_OK:
            self.messages()
        if status != JOB_OK:
            raise ValueError

    def layer(self, index, text):
        lib = self.lib
        while True:
            expr = (lib.ddjvu_document_get_pagetext(self.doc, index, b"page") if text
                    else lib.ddjvu_document_get_pageanno(self.doc, index))
            if expr != DUMMY:
                break
            self.messages()
        if not expr:
            return b""
        try:
            if text:
                return lib.miniexp_to_str(lib.miniexp_nth(5, expr)) or b""
            forms = lib.miniexp_to_str(lib.miniexp_pname(expr, 0)) or b""
            return forms[1:-1] if forms.startswith(b"(") else b""
        finally:
            lib.ddjvu_miniexp_release(self.doc, expr)

    def request(self, op, index, w, h):
        if index >= self.count:
            raise ValueError
        lib = self.lib
        if op == b'P':
            # DjVuLibre starts decoding asynchronously. GTK can lay out the
            # reader before we need the final pixel dimensions.
            self.release_pending()
            page = lib.ddjvu_page_create_by_pageno(self.doc, index)
            if page:
                self.pending = index, page
            return b""
        if op == b'I':
            import json
            ids = {}
            aliases = {}
            info = FileInfo()
            for n in range(lib.ddjvu_document_get_filenum(self.doc)):
                self.wait(lib.ddjvu_document_get_fileinfo_imp, self.doc, n, c.byref(info), c.sizeof(info))
                if info.kind == b'P' and 0 <= info.number < self.count:
                    if info.identifier:
                        ids[info.identifier.decode("utf-8", "replace")] = info.number
                    for alias in (info.name, info.title):
                        if alias:
                            aliases.setdefault(alias.decode("utf-8", "replace"), info.number)
            return json.dumps(aliases | ids, ensure_ascii=False).encode()
        if op == b'S':
            info = Info()
            self.wait(lib.ddjvu_document_get_pageinfo_imp, self.doc, index, c.byref(info), c.sizeof(info))
            return struct.pack('!II', info.width, info.height)
        if op in (b'T', b'A'):
            return self.layer(index, op == b'T')
        if op != b'R' or not (0 < w <= 4096 and 0 < h <= 4096 and w*h <= 12*1024*1024):
            raise ValueError
        if self.pending is not None and self.pending[0] == index:
            _, page = self.pending
            self.pending = None
        else:
            self.release_pending()
            page = lib.ddjvu_page_create_by_pageno(self.doc, index)
        if not page:
            raise ValueError
        job = lib.ddjvu_page_job(page)
        try:
            self.wait(lib.ddjvu_job_status, job)
            rect = Rect(0, 0, w, h)
            pixels = c.create_string_buffer(w*h*3)
            if not lib.ddjvu_page_render(page, 0, c.byref(rect), c.byref(rect), self.fmt, w*3, pixels):
                raise ValueError
            return pixels
        finally:
            lib.ddjvu_job_release(job)


def main():
    with socket.socket(fileno=0) as channel:
        try:
            lib = library()
        except (OSError, AttributeError):
            channel.sendall(b'-')
            return
        ctx = lib.ddjvu_context_create(b"Malferma Libro")
        if not ctx:
            channel.sendall(b'-')
            return
        channel.sendall(b'+')
        size, = struct.unpack('!I', channel.recv(4, socket.MSG_WAITALL))
        if not 0 < size <= 64 * 1024 * 1024:
            return
        data = channel.recv(size, socket.MSG_WAITALL)
        if len(data) != size:
            return
        decoder = Decoder(lib, ctx, data)
        del data
        try:
            channel.sendall(struct.pack('!I', decoder.count))
            while request := channel.recv(13, socket.MSG_WAITALL):
                result = decoder.request(*struct.unpack('!cIII', request))
                channel.sendall(struct.pack('!I', len(result)))
                channel.sendall(result)
                del result
        finally:
            decoder.close()


if __name__ == '__main__':
    main()
