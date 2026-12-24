"""Host implementation of the proposed STM32 to EG800Z framing protocol."""
from binascii import crc_hqx
from struct import Struct, pack, unpack_from

SYNC = b"\xaa\x55"
HEADER = Struct("<BBHH")
MAX_PAYLOAD = 128


def encode(kind, seq, payload):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("oversized payload")
    body = HEADER.pack(1, kind, seq, len(payload)) + payload
    return SYNC + body + pack("<H", crc_hqx(body, 0xffff))


class Decoder:
    def __init__(self):
        self.buf = bytearray()
        self.bad_headers = self.bad_crc = 0

    def feed(self, chunk, timeout=False):
        """Use feed(b'', timeout=True) after a partial frame times out."""
        self.buf.extend(chunk)
        frames = []
        while self.buf:
            pos = self.buf.find(SYNC)
            if pos < 0:
                self.buf[:] = b"\xaa" if self.buf.endswith(b"\xaa") and not timeout else b""
                break
            del self.buf[:pos]
            if len(self.buf) < 8:
                if timeout:
                    self.buf.clear()
                break
            version, kind, seq, size = HEADER.unpack_from(self.buf, 2)
            end = 8 + size
            if version != 1 or size > MAX_PAYLOAD:
                self.bad_headers += 1
            elif len(self.buf) < end + 2:
                if not timeout:
                    break
            elif crc_hqx(self.buf[2:end], 0xffff) != unpack_from("<H", self.buf, end)[0]:
                self.bad_crc += 1
            else:
                frames.append((kind, seq, bytes(self.buf[8:end])))
                del self.buf[:end + 2]
                continue
            # A broken frame can contain the beginning of the next valid one.
            del self.buf[:1]
        return frames
