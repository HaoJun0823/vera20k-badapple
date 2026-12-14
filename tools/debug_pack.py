# -*- coding: utf-8 -*-
"""临时诊断：逐块解压 IsoMapPack5，找出坏块。"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify_map import read_pack, lzo1x_decompress

path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    'map', 'badapple.map')
data = read_pack(path, 'IsoMapPack5')
print('pack total bytes:', len(data))
pos = 0
idx = 0
while pos + 4 <= len(data):
    src_len, dst_len = struct.unpack('<HH', data[pos:pos + 4])
    pos += 4
    chunk = data[pos:pos + src_len]
    try:
        out = lzo1x_decompress(chunk)
        status = 'OK' if len(out) == dst_len else f'LEN {len(out)}!={dst_len}'
    except Exception as e:
        status = f'{type(e).__name__}: {e}'
    print(f'chunk {idx}: src={src_len} dst={dst_len} -> {status}')
    pos += src_len
    idx += 1
    if idx > 30:
        print('...too many chunks, stop')
        break
