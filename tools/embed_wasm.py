# -*- coding: utf-8 -*-
"""把 bad_apple.wasm 嵌进地图，生成最终可直接加载的地图。

复刻 asset wasm-embed：模块经分块 LZO 字面量流压缩 + base64，写到
[VeraWasmRulesPack]，并在 [VeraWasm] 写 Api=1.0 / RulesSize=。
"""
import base64, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_map import compress_chunks, PACK_LINE
from verify_map import decompress_chunks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, 'map', 'badapple.map')
WASM = os.path.join(ROOT, 'module', 'target', 'wasm32-unknown-unknown', 'release', 'bad_apple.wasm')
OUT = os.path.join(ROOT, 'map', 'badapple-playable.map')

module = open(WASM, 'rb').read()
packed = compress_chunks(module)
# read back to prove roundtrip (uses engine-identical decompressor)
back = decompress_chunks(packed, len(module))
assert back == module, 'LZO roundtrip failed'

enc = base64.b64encode(packed).decode('ascii')
lines = [f"{i // PACK_LINE + 1}={enc[i:i+PACK_LINE]}"
         for i in range(0, len(enc), PACK_LINE)]

text = open(BASE, encoding='utf-8').read().rstrip('\n')
# Replace/append [VeraWasmRulesPack]
import re
new_section = '[VeraWasmRulesPack]\n' + '\n'.join(lines) + '\n'
if re.search(r'(?m)^\[VeraWasmRulesPack\]\s*$', text):
    text = re.sub(r'(?m)^\[VeraWasmRulesPack\]\s*$.*?(?=\n\[|\Z)', new_section.rstrip('\n'), text, flags=re.S)
else:
    text += '\n\n' + new_section.rstrip('\n')
# [VeraWasm]
if re.search(r'(?m)^\[VeraWasm\]\s*$', text):
    text = re.sub(r'(?m)^\[VeraWasm\]\s*$.*?(?=\n\[|\Z)',
                  f'[VeraWasm]\nApi=1.0\nRulesSize={len(module)}', text, flags=re.S)
else:
    text += '\n\n[VeraWasm]\nApi=1.0\nRulesSize=%d' % len(module)

open(OUT, 'w', encoding='utf-8', newline='\n').write(text + '\n')
print(f'嵌入完成: {OUT}')
print(f'  wasm {len(module)} 字节 -> pack {len(packed)} 字节, {len(lines)} 行')
