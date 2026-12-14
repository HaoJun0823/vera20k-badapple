# -*- coding: utf-8 -*-
"""
Bad Apple 演示地图生成器
========================

生成一张地形格按「小地图正方形图像」铺成菱形的地图。

关键：等距投影下，小地图上
  小地图 x = rx - ry
  小地图 y = rx + ry
所以图像格 (col,row) 对应的地形格是
  rx = RX0 + col + row
  ry = RY0 + row - col
地形只铺这些格子 → 小地图边界正好贴着画面，画面铺满小地图。

地图头 Size 必须覆盖所有地形格坐标。局部校验用 verify_map.py。
"""

import base64
import os
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "map", "badapple.map")

# 必须与 WASM 模块和 make_frames.py 一致。
GRID_W, GRID_H = 96, 72
RX0, RY0 = 8, 103
PACK_BLOCK = 8192     # 与引擎 util/lzo.rs 一致
PACK_LINE = 70
CELL_BYTES = 11

# 引擎 playfield 判定（MapClass::IsCellInPlayfield）：
#   low = W + 2*top,  high = W + 2 + 2*(LocalHeight + top)
#   要求 low < rx+ry <= high，且 |rx-ry| < W - 2*left
# 另外雷达表面要求地形最大 diff == W-5，否则 CellToRadarPixel 原点错位。
# 96x72 画面：diff∈[-95,95] → W=100；sum∈[111,253] ⊂ (104,270]，全部有效。
W, H = 100, 90
SHIFT_X = SHIFT_Y = 0

# 地图里所有地形格（平移后）
TERRAIN_CELLS = []
for row in range(GRID_H):
    for col in range(GRID_W):
        rx = RX0 + col + row + SHIFT_X
        ry = RY0 + row - col + SHIFT_Y
        TERRAIN_CELLS.append((rx, ry))

# 两个 AI 的 MCV 出生点（waypoint 1/2），画面菱形正下方（sum=260 > 253）。
# 用围墙（GAWALL overlay id=2）各围一圈，防止 AI 把 MCV 开进画面干扰。
MCV_SPOTS = [(130, 130), (150, 110)]
WALL_ID = 2          # GAWALL，RA2 零售 [OverlayTypes] 索引 2
NO_OVERLAY = 0xFF
OVERLAY_SIDE = 512   # Retail grid side (1 << 9)


def wall_cells():
    """每个 MCV 周围 8 格围墙（3x3 减中心），去重。"""
    cells = set()
    for mx, my in MCV_SPOTS:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                cells.add((mx + dx, my + dy))
    return cells


def write_vle(out, extra):
    while extra > 255:
        out.append(0)
        extra -= 255
    out.append(extra)


def lzo1x_literal_stream(block):
    """复刻引擎 lzo1x_stream(block, search_matches=false)：纯字面量 + 结束标记。"""
    out = bytearray()
    count = len(block)
    if count == 0:
        out.extend([0x11, 0x00, 0x00])
        return bytes(out)
    if count <= 238:
        out.append(17 + count)
    else:
        out.append(0)
        write_vle(out, count - 18)
    out.extend(block)
    out.extend([0x11, 0x00, 0x00])      # 结束标记
    return bytes(out)


def compress_chunks(data):
    out = bytearray()
    for i in range(0, len(data), PACK_BLOCK):
        block = data[i:i + PACK_BLOCK]
        stream = lzo1x_literal_stream(block)
        out.extend(struct.pack("<H", len(stream)))
        out.extend(struct.pack("<H", len(block)))
        out.extend(stream)
    return bytes(out)


def push_pack(lines, section, data):
    enc = base64.b64encode(data).decode("ascii")
    lines.append(f"[{section}]")
    for i in range(0, len(enc), PACK_LINE):
        lines.append(f"{i // PACK_LINE + 1}={enc[i:i + PACK_LINE]}")
    lines.append("")


def build_cells():
    """菱形地形：只写画面用到的格子，坐标 (0,0) 是结束标记要跳过。"""
    cells = bytearray()
    seen = set()
    for x, y in TERRAIN_CELLS:
        if x == 0 and y == 0:
            continue
        seen.add((x, y))
        cells.extend(struct.pack("<h", x))
        cells.extend(struct.pack("<h", y))
        cells.extend(struct.pack("<i", 0))   # tile_index
        cells.append(0)                       # sub_tile
        cells.append(0)                       # z
        cells.append(0)                       # legacy_ice_byte
    return bytes(cells), seen


def main():
    cells_bytes, seen = build_cells()
    cells_packed = compress_chunks(cells_bytes)
    print(f"地形格 {len(TERRAIN_CELLS)} 个，去重 {len(seen)}，pack {len(cells_packed)} 字节")
    print(f"地图头 {W}x{H}, 坐标范围 rx∈[{RX0},{RX0+GRID_W+GRID_H-2}] ry∈[{RY0-GRID_W+1},{RY0+GRID_H-1}]")

    # waypoint 0 在画面中心：观战镜头直接对准 Bad Apple。
    # waypoint 1/2 是 AI 的 MCV 出生点，放到画面菱形正下方（sum>127），
    # 这样 MCV 提供 BaseUnit 防判负，又不会占用小地图的 Bad Apple 像素。
    cx = RX0 + GRID_W // 2
    cy = RY0 + GRID_H // 2
    starts = [
        (cx, cy),                    # 0: 观战镜头 -> 画面中心 (56,139)
        MCV_SPOTS[0],                # 1: MCV，sum=260 画面外底部
        MCV_SPOTS[1],                # 2: MCV，sum=260 画面外底部
    ]

    lines = []
    lines.append("[Basic]")
    lines.append(f"Name=Bad Apple Stage {W}x{H}")
    lines.append("NewINIFormat=4")
    lines.append("MultiplayerOnly=1")
    lines.append("Official=no")
    lines.append("FreeRadar=yes")
    lines.append("")
    lines.append("[Map]")
    lines.append("Theater=TEMPERATE")
    lines.append(f"Size=0,0,{W},{H}")
    lines.append(f"LocalSize=0,0,{W},{H}")
    lines.append("")
    lines.append("[Lighting]")
    lines.append("Ambient=1.0")
    lines.append("Red=1.0")
    lines.append("Green=1.0")
    lines.append("Blue=1.0")
    lines.append("Ground=0.0")
    lines.append("Level=0.032")
    lines.append("")
    # 引擎解码：rx = value % 1000, ry = value // 1000
    lines.append("[Waypoints]")
    for idx, (wx, wy) in enumerate(starts):
        lines.append(f"{idx}={wy * 1000 + wx}")
    lines.append("")

    # 不给 [Structures]：MCV 由引擎开局生成，围墙用 overlay 铺。
    # OverlayPack / OverlayDataPack：全 0xFF = 无 overlay，围墙格 = GAWALL(2)。
    from lcw import pack_blocks

    walls = wall_cells()
    identity = bytearray([NO_OVERLAY]) * (OVERLAY_SIDE * OVERLAY_SIDE)
    data_pack = bytearray(OVERLAY_SIDE * OVERLAY_SIDE)  # 全 0 = 第一帧
    for wx, wy in walls:
        idx = wy * OVERLAY_SIDE + wx
        identity[idx] = WALL_ID
    push_pack(lines, "OverlayPack", pack_blocks(bytes(identity)))
    push_pack(lines, "OverlayDataPack", pack_blocks(bytes(data_pack)))
    print(f"围墙格 {len(walls)} 个，围绕 MCV {MCV_SPOTS}")

    push_pack(lines, "IsoMapPack5", cells_packed)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    print(f"生成 {OUT}")


if __name__ == "__main__":
    main()
