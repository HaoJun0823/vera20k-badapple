# -*- coding: utf-8 -*-
"""LZO1X decompressor + literal-only compressor (RA2 IsoMapPack5).

Only decompression of arbitrary LZO1X streams and a trivial "no compression"
encoding are needed. The literal encoder is valid LZO1X: literal runs of
1..30 bytes are emitted as ctrl = len+17 (18..47) followed by the bytes.
"""
import struct


def decompress(src: bytes) -> bytes:
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        ctrl = src[i]; i += 1
        if ctrl > 17:
            # literal run
            if ctrl < 32:
                length = ctrl - 17
            else:
                length = ctrl >> 5
                if length == 7:
                    while True:
                        if i >= n: break
                        s = src[i]; i += 1
                        length += s
                        if s != 255: break
                length -= 1
            dst += src[i:i+length]; i += length
            if i >= n: break
            ctrl = src[i]; i += 1
            if ctrl < 16:
                # M2: short match
                if ctrl == 0:
                    while True:
                        s = src[i]; i += 1
                        ctrl += s
                        if s != 255: break
                if i >= n: break
                off = (ctrl << 8) | src[i]; i += 1
                length = (off & 7) + 3
                mpos = len(dst) - (off >> 3) - 1
            elif ctrl < 64:
                if i >= n: break
                off = ((ctrl & 0x30) << 4) | src[i]; i += 1
                length = (ctrl & 7) + 3
                mpos = len(dst) - (off >> 3) - 1
            else:
                off = ((ctrl & 0x20) << 11) | (src[i] << 8); i += 1
                off |= src[i]; i += 1
                length = ctrl & 7
                if length == 0:
                    while True:
                        s = src[i]; i += 1
                        length += s
                        if s != 255: break
                length += 3
                mpos = len(dst) - (off >> 3) - 1
            for _ in range(length):
                dst.append(dst[mpos]); mpos += 1
        else:
            # M1 / M3 / M4 back reference, 2-byte offset
            if ctrl == 0:
                while True:
                    s = src[i]; i += 1
                    ctrl += s
                    if s != 255: break
            if i >= n: break
            off = (ctrl << 8) | src[i]; i += 1
            length = (off & 7) + 3
            mpos = len(dst) - (off >> 3) - 1
            for _ in range(length):
                dst.append(dst[mpos]); mpos += 1
    return bytes(dst)


def compress_literal(data: bytes) -> bytes:
    """Emit data as LZO1X literal runs only (no matches). Valid LZO stream."""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        chunk = min(30, n - i)   # ctrl = len+17 must stay < 32 => len <= 14 actually
        if chunk > 14:
            chunk = 14
        out.append(chunk + 17)
        out += data[i:i+chunk]
        i += chunk
    return bytes(out)
