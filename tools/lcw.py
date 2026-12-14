# -*- coding: utf-8 -*-
"""LCW (Format80) 编码器，复刻引擎 src/util/lcw.rs 的解码格式。

只用到两种命令，足以编码任意数据：
  Case 1 literal : 0x80 | count(1..=63)，后跟 count 个字面量字节
  Case 4 RLE fill: 0xFE, u16 count(LE), u8 value
  End marker     : 0x80 (count=0)
"""

import struct


def lcw_encode(data):
    """把一段字节编码成 LCW 流（可被引擎 lcw_decompress 还原）。"""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        # 从 i 起连续相同字节的长度（RLE fill 上限 65535）
        run = 1
        while i + run < n and data[i + run] == data[i] and run < 65535:
            run += 1

        if run >= 4:
            # RLE fill 划算：4 字节开销编码 run 个字节
            out.append(0xFE)
            out.extend(struct.pack("<H", run))
            out.append(data[i])
            i += run
            continue

        # literal：收集字节，遇到下一段长 run 或满 63 就收尾
        lit = bytearray()
        while i < n and len(lit) < 63:
            r = 1
            while i + r < n and data[i + r] == data[i] and r < 4:
                r += 1
            if r >= 4 and lit:
                break
            lit.append(data[i])
            i += 1
        out.append(0x80 | len(lit))
        out.extend(lit)

    out.append(0x80)  # 结束标记
    return bytes(out)


def pack_blocks(data, block=65535):
    """把数据切成 <=block 的段，每段独立 LCW 编码，拼成 decoded_blocks 可读格式。

    格式：重复 [u16 in_len][u16 out_len][in_bytes]，最后 [0,0] 结束。
    """
    out = bytearray()
    for off in range(0, len(data), block):
        chunk = bytes(data[off:off + block])
        enc = lcw_encode(chunk)
        if len(enc) > 0xFFFF:
            raise ValueError("compressed block too large")
        out.extend(struct.pack("<H", len(enc)))
        out.extend(struct.pack("<H", len(chunk)))
        out.extend(enc)
    out.extend(struct.pack("<HH", 0, 0))
    return bytes(out)


def lcw_decode_check(src, expected_len):
    """用引擎同款逻辑解码，供往返自检。返回解码后的 bytearray。"""
    dest = bytearray()
    si = 0
    while si < len(src):
        cmd = src[si]
        si += 1
        if cmd & 0x80 == 0:
            second = src[si]
            si += 1
            count = ((cmd & 0x70) >> 4) + 3
            dist = ((cmd & 0x0F) << 8) | second
            for _ in range(count):
                dest.append(dest[-dist])
        elif cmd & 0x40 == 0:
            count = cmd & 0x3F
            if count == 0:
                break
            dest.extend(src[si:si + count])
            si += count
        else:
            lower = cmd & 0x3F
            if lower == 0x3E:
                count = struct.unpack_from("<H", src, si)[0]
                value = src[si + 2]
                si += 3
                dest.extend(bytes([value]) * count)
            elif lower == 0x3F:
                count = struct.unpack_from("<H", src, si)[0]
                pos = struct.unpack_from("<H", src, si + 2)[0]
                si += 4
                for k in range(count):
                    dest.append(dest[pos + k])
            else:
                count = lower + 3
                pos = struct.unpack_from("<H", src, si)[0]
                si += 2
                for k in range(count):
                    dest.append(dest[pos + k])
    return dest[:expected_len]


if __name__ == "__main__":
    import os
    import random

    random.seed(42)
    # 真实场景：几乎全是 0xFF（无 overlay），只有零星围墙格 = 2。
    sparse = bytearray([0xFF]) * 262144
    for cell in (60 + 75 * 512, 75 + 60 * 512, 38460, 100, 200000):
        sparse[cell] = 2
    cases = [
        bytes([0xFF]) * 262144,
        bytes(262144),
        bytes(sparse),
    ]
    for idx, data in enumerate(cases):
        packed = pack_blocks(data)
        # 复刻 decoded_blocks：逐块解出再拼接
        out = bytearray()
        p = 0
        while p + 4 <= len(packed):
            in_len, out_len = struct.unpack_from("<HH", packed, p)
            p += 4
            if in_len == 0 and out_len == 0:
                break
            enc = packed[p:p + in_len]
            p += in_len
            out.extend(lcw_decode_check(enc, out_len))
        ok = bytes(out) == data
        print(f"case {idx}: raw={len(data)} packed={len(packed)} decoded={len(out)} match={ok}")
        assert ok
    print("LCW round-trip OK")
