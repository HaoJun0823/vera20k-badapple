# -*- coding: utf-8 -*-
"""
Bad Apple 帧数据生成器（差量版）
================================

把 video/badapple.mp4 转成 WASM 模块能直接读取的「逐帧变化事件流」。

为什么不存整帧位图
------------------
旧版每帧存一张位图，模块运行时扫描全部格子做差量。地图 wasm 每帧只有
100,000 次运算预算，扫描一个格子约 37 ops、造一个单位约 121 ops，所以
网格最多只能到 26x19=494 格——画面在小地图上很小。

新版在**生成时**就算好每帧哪些格子要开、哪些要关，模块运行时只处理这些
事件。一帧通常只有几十到几百个变化，预算不再是网格尺寸的瓶颈。

输出格式（module/src/frames.bin）
---------------------------------
  [u32 FRAME_COUNT][u32 GRID_W][u32 GRID_H]
  [FRAME_COUNT 个 u32: 每帧事件在表中的起始下标]
  [FRAME_COUNT 个 u16: 每帧事件数]
  [事件表: 每个事件 4 字节 = u16 cell_index + u8 op + u8 pad]
      op = 1 创建（亮），op = 0 移除（暗）

模块用「帧号 → 起止下标」直接定位，不扫描无关格子。

坐标约定
--------
cell_index = row * GRID_W + col，是**屏幕正方形网格**的行列，不是地图地形格。
模块内部再做等距逆变换把 (col,row) 映射到 (rx,ry)。

用法：
  python tools/make_frames.py --grid 96x72 --fps 15 --threshold 100
"""

import argparse
import os
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO = os.path.join(ROOT, "video", "badapple.mp4")
OUT_BIN = os.path.join(ROOT, "module", "src", "frames.bin")
OUT_RS = os.path.join(ROOT, "module", "src", "frame_data.rs")


def parse_grid(text):
    w, h = text.lower().split("x")
    return int(w), int(h)


def extract_gray_frames(video, grid_w, grid_h, fps):
    """让 ffmpeg 输出缩放后的灰度原始帧，返回 (帧数, 全部字节)。"""
    # area 缩放对二值化最稳：缩小后亮度接近平均值，不会在边缘产生振铃亮点。
    vf = f"scale={grid_w}:{grid_h}:flags=area,format=gray"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", video,
        "-vf", vf,
        "-r", str(fps),
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "-",
    ]
    print("运行:", " ".join(cmd))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        print("ffmpeg 失败:", proc.stderr.decode("utf-8", "replace"))
        sys.exit(1)
    data = proc.stdout
    per_frame = grid_w * grid_h
    data = data[: len(data) // per_frame * per_frame]
    return len(data) // per_frame, data


def build_diffs(count, raw, grid_w, grid_h, threshold):
    """二值化每帧，并与上一帧比较，产出 (每帧事件列表, 每帧亮格数)。"""
    cells = grid_w * grid_h
    frames = []
    prev = None
    max_events = 0
    max_lit = 0
    for fi in range(count):
        frame = raw[fi * cells : (fi + 1) * cells]
        bits = bytes(1 if p >= threshold else 0 for p in frame)
        events = []  # (cell_index, op)  op: 1=create, 0=remove
        if prev is None:
            # 首帧：全部按「亮」创建，暗格不动（本来就空）
            for i, b in enumerate(bits):
                if b:
                    events.append((i, 1))
        else:
            for i, b in enumerate(bits):
                if b != prev[i]:
                    events.append((i, b))
        lit = sum(bits)
        max_lit = max(max_lit, lit)
        max_events = max(max_events, len(events))
        frames.append(events)
        prev = bits
    return frames, max_events, max_lit


def write_blob(path, count, grid_w, grid_h, frames):
    """把差量表写成紧凑二进制。"""
    out = bytearray()
    out.extend(struct.pack("<III", count, grid_w, grid_h))
    offsets = []
    pos = 0
    for events in frames:
        offsets.append(pos)
        pos += len(events)
    for off in offsets:
        out.extend(struct.pack("<I", off))
    for events in frames:
        out.extend(struct.pack("<H", len(events)))
    for events in frames:
        for cell, op in events:
            out.extend(struct.pack("<HBB", cell, op, 0))
    with open(path, "wb") as f:
        f.write(out)
    return len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default=VIDEO)
    ap.add_argument("--grid", default="96x72", help="屏幕正方形网格 宽x高")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--threshold", type=int, default=100)
    args = ap.parse_args()

    grid_w, grid_h = parse_grid(args.grid)
    if not os.path.isfile(args.video):
        print("找不到视频:", args.video)
        sys.exit(1)

    count, raw = extract_gray_frames(args.video, grid_w, grid_h, args.fps)
    frames, max_events, max_lit = build_diffs(count, raw, grid_w, grid_h, args.threshold)
    size = write_blob(OUT_BIN, count, grid_w, grid_h, frames)

    with open(OUT_RS, "w", encoding="utf-8") as f:
        f.write("// 由 tools/make_frames.py 自动生成，请勿手改。\n")
        f.write(f"pub const GRID_W: u16 = {grid_w};\n")
        f.write(f"pub const GRID_H: u16 = {grid_h};\n")
        f.write(f"pub const FRAME_COUNT: u32 = {count};\n")
        f.write(f"pub const CELLS: usize = {grid_w * grid_h};\n")

    total_events = sum(len(e) for e in frames)
    print(f"完成: {count} 帧, 网格 {grid_w}x{grid_h} = {grid_w * grid_h} 格")
    print(f"  事件总数 {total_events}, 单帧最多 {max_events} 个变化")
    print(f"  单帧最多亮格 {max_lit}/{grid_w * grid_h}")
    print(f"  数据 {size / 1024:.0f} KB -> {OUT_BIN}")


if __name__ == "__main__":
    main()
