# -*- coding: utf-8 -*-
"""用与引擎 util/lzo.rs 完全一致的逻辑，验证生成的地图地形 pack 能解压还原。"""
import base64, re, struct

def read_pack(path, section):
    text = open(path, encoding='utf-8', errors='replace').read()
    m = re.search(rf'\[{section}\]\n(.*?)(?=\n\[|\Z)', text, re.S)
    if not m: return b''
    lines = [l.split('=', 1)[1].strip() for l in m.group(1).splitlines() if '=' in l]
    return base64.b64decode(''.join(lines))

def read_size(path):
    text = open(path, encoding='utf-8', errors='replace').read()
    m = re.search(r'\[Map\][^\[]*?Size=.*?,.*?,(\d+),(\d+)', text, re.S)
    if not m: raise ValueError('no [Map] Size=')
    return int(m.group(1)), int(m.group(2))

def read_byte(src, ip):
    if ip[0] >= len(src): raise EOFError
    b = src[ip[0]]; ip[0] += 1; return b

def read_u16(src, ip):
    lo = read_byte(src, ip); hi = read_byte(src, ip); return lo | (hi << 8)

def read_vle(src, ip):
    extra = 0
    while True:
        b = read_byte(src, ip)
        if b != 0: return extra + b
        extra += 255

def copy_literals(src, ip, dst, op, count):
    for _ in range(count):
        dst.append(read_byte(src, ip)); op[0] += 1

def copy_match(dst, op, dist, length):
    start = len(dst) - dist
    if start < 0: raise ValueError(f'bad backref dist={dist} pos={len(dst)}')
    for _ in range(length):
        dst.append(dst[start]); start += 1; op[0] += 1

def lzo1x_decompress(src):
    dst = bytearray(); ip = [0]; op = [0]
    if not src: return bytes(dst)
    cmd = read_byte(src, ip); state = 0
    if cmd > 17:
        count = cmd - 17
        copy_literals(src, ip, dst, op, count)
        if count < 4:
            state = count; cmd = read_byte(src, ip)
        else:
            state = 4; cmd = read_byte(src, ip)
            if cmd < 16:
                dist = (cmd >> 2) + (read_byte(src, ip) << 2) + 2049
                copy_match(dst, op, dist, 3); state = cmd & 3
                if state: copy_literals(src, ip, dst, op, state)
                cmd = read_byte(src, ip)
    while True:
        if cmd < 16:
            if state == 0:
                length = cmd
                if length == 0:
                    length = 15 + read_vle(src, ip)
                length += 3
                copy_literals(src, ip, dst, op, length)
                cmd = read_byte(src, ip)
                if cmd < 16:
                    dist = (cmd >> 2) + (read_byte(src, ip) << 2) + 2049
                    copy_match(dst, op, dist, 3); state = cmd & 3
                    if state: copy_literals(src, ip, dst, op, state)
                    cmd = read_byte(src, ip); continue
            else:
                dist = (cmd >> 2) + (read_byte(src, ip) << 2) + 1
                copy_match(dst, op, dist, 2); state = cmd & 3
                if state: copy_literals(src, ip, dst, op, state)
                cmd = read_byte(src, ip); continue
        if cmd >= 64:
            len_part = cmd >> 5; dist_lo = (cmd >> 2) & 7
            dist_hi = read_byte(src, ip)
            dist = (dist_hi << 3) + dist_lo + 1; match_len = len_part + 1
        elif cmd >= 32:
            length = cmd & 31
            if length == 0: length = 31 + read_vle(src, ip)
            match_len = length + 2; word = read_u16(src, ip)
            dist = (word >> 2) + 1; state = word & 3
            copy_match(dst, op, dist, match_len)
            if state: copy_literals(src, ip, dst, op, state)
            cmd = read_byte(src, ip); continue
        else:
            length = cmd & 7
            if length == 0: length = 7 + read_vle(src, ip)
            match_len = length + 2
            high_dist = (cmd & 8) << 11; word = read_u16(src, ip)
            low_dist = word >> 2
            if high_dist == 0 and low_dist == 0:
                return bytes(dst)
            dist = high_dist + low_dist + 16384; state = word & 3
            copy_match(dst, op, dist, match_len)
            if state: copy_literals(src, ip, dst, op, state)
            cmd = read_byte(src, ip); continue
        state = cmd & 3
        copy_match(dst, op, dist, match_len)
        if state: copy_literals(src, ip, dst, op, state)
        cmd = read_byte(src, ip)

def decompress_chunks(data, maximum):
    output = bytearray(); pos = 0
    while pos + 4 <= len(data):
        src_len = struct.unpack('<H', data[pos:pos+2])[0]
        dst_len = struct.unpack('<H', data[pos+2:pos+4])[0]
        pos += 4
        if src_len == 0 and dst_len == 0: break
        written = lzo1x_decompress(data[pos:pos+src_len])
        output.extend(written[:dst_len]); pos += src_len
    return bytes(output)

if __name__ == '__main__':
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else 'map/badapple.map'
    pack = read_pack(path, 'IsoMapPack5')
    w, h = read_size(path)
    out = decompress_chunks(pack, 16 << 20)
    expected = 48 * 36 * 11  # 48x36 个画面格，每格 11 字节（建筑由 WASM 创建）
    print(f'map header: {w}x{h}')
    print('pack bytes:', len(pack), 'decoded bytes:', len(out), 'expected:', expected)
    ok = len(out) == expected
    if ok:
        # verify all cells are flat zero and none is the (0,0) end marker
        bad = 0
        for o in range(0, len(out), 11):
            x, y = struct.unpack('<hh', out[o:o+4])
            tile = struct.unpack('<i', out[o+4:o+8])[0]
            sub, z, ice = out[o+8], out[o+9], out[o+10]
            if (x == 0 and y == 0) or tile != 0 or z != 0 or sub != 0 or ice != 0: bad += 1
        print('cells:', len(out)//11, 'bad records:', bad)
        ok = bad == 0
    print('VERIFY:', 'PASS' if ok else 'FAIL')
