# -*- coding: utf-8 -*-
"""
Bad Apple 帧数据生成器（差量 + Bayer 抖动版）
============================================

把原片转成 WASM 模块能直接读取的「逐帧变化事件流」。

为什么用 Bayer 抖动
------------------
小地图上的坦克只有「有/无」两态，但可以靠空间分布做灰阶：4x4 Bayer
阈值矩阵把灰度值转成黑白点阵，暗部点稀、亮部点密，肉眼看到的就是灰阶。
相比加 house 配色，抖动不增加单位成本，也不需要额外的 MCV 防判负。

输出格式（module/src/frames.bin）
---------------------------------
  [u32 FRAME_COUNT][u32 GRID_W][u32 GRID_H]
  [FRAME_COUNT 个 u32: 每帧事件在表中的起始下标]
  [FRAME_COUNT 个 u16: 每帧事件数]
  [事件表: 每个事件 u16 = cell_index<<1 | op]  (2 字节，省一半体积)
      op = 1 创建（亮），op = 0 移除（暗）

地图文件有 8 MiB 传输上限，事件压到 2 字节才能塞进 ~150 万事件。

用法：
  python tools/make_frames.py --source "G:/Downloads/Bad Apple but it's in 4k 60fps.mp4" \
      --grid 96x72 --fps 90 --dither bayer
"""

import argparse
import glob
import os
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO = os.path.join(ROOT, "video", "badapple.mp4")
OUT_BIN = os.path.join(ROOT, "module", "src", "frames.bin")
OUT_RS = os.path.join(ROOT, "module", "src", "frame_data.rs")

# 4x4 Bayer 阈值矩阵，值 *16+8 覆盖 8..248，避免纯黑全灭/纯白全亮。
BAYER = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)


def parse_grid(text):
    w, h = text.lower().split("x")
    return int(w), int(h)


def bayer_threshold(grid_w, grid_h):
    """返回 (grid_h, grid_w) 的阈值表。"""
    return bytes(
        (BAYER[row % 4][col % 4] * 16 + 8)
        for row in range(grid_h)
        for col in range(grid_w)
    )


def extract_gray_frames(video, grid_w, grid_h, fps):
    """让 ffmpeg 输出缩放后的灰度原始帧，返回 (帧数, 全部字节)。"""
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
    print("运行: ffmpeg ...", flush=True)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        print("ffmpeg 失败:", proc.stderr.decode("utf-8", "replace"))
        sys.exit(1)
    data = proc.stdout
    per_frame = grid_w * grid_h
    data = data[: len(data) // per_frame * per_frame]
    return len(data) // per_frame, data


def build_diffs(count, raw, grid_w, grid_h, threshold, dither):
    """二值化每帧，并与上一帧比较，产出 (每帧事件列表, 每帧亮格数)。"""
    cells = grid_w * grid_h
    thresh = bayer_threshold(grid_w, grid_h) if dither == "bayer" else None
    frames = []
    prev = None
    max_events = 0
    max_lit = 0
    for fi in range(count):
        base = fi * cells
        if thresh is None:
            bits = bytes(1 if p >= threshold else 0 for p in raw[base:base + cells])
        else:
            bits = bytes(1 if raw[base + i] >= thresh[i] else 0 for i in range(cells))
        events = []  # (cell_index, op)  op: 1=create, 0=remove
        if prev is None:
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
    """把差量表写成紧凑二进制（事件 2 字节）。"""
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
            out.extend(struct.pack("<H", (cell << 1) | op))
    with open(path, "wb") as f:
        f.write(out)
    return len(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=None, help="源视频，默认 video/badapple.mp4")
    ap.add_argument("--video", default=VIDEO, help="（兼容旧参数）")
    ap.add_argument("--grid", default="96x72", help="屏幕正方形网格 宽x高")
    ap.add_argument("--fps", type=int, default=90)
    ap.add_argument("--threshold", type=int, default=100)
    ap.add_argument("--dither", choices=["bayer", "none"], default="bayer")
    args = ap.parse_args()

    video = args.source or args.video
    if not os.path.isfile(video) and "*" in video:
        found = glob.glob(video)
        if found:
            video = found[0]
    grid_w, grid_h = parse_grid(args.grid)
    if not os.path.isfile(video):
        print("找不到视频:", video)
        sys.exit(1)

    print(f"源视频: {video}")
    count, raw = extract_gray_frames(video, grid_w, grid_h, args.fps)
    frames, max_events, max_lit = build_diffs(
        count, raw, grid_w, grid_h, args.threshold, args.dither
    )
    size = write_blob(OUT_BIN, count, grid_w, grid_h, frames)

    with open(OUT_RS, "w", encoding="utf-8", newline="\n") as f:
        f.write("// 由 tools/make_frames.py 自动生成，请勿手改。\n")
        f.write(f"pub const GRID_W: u16 = {grid_w};\n")
        f.write(f"pub const GRID_H: u16 = {grid_h};\n")
        f.write(f"pub const FRAME_COUNT: u32 = {count};\n")
        f.write(f"pub const CELLS: usize = {grid_w * grid_h};\n")

    total_events = sum(len(e) for e in frames)
    print(f"完成: {count} 帧, 网格 {grid_w}x{grid_h} = {grid_w * grid_h} 格")
    print(f"  抖动: {args.dither}, 单帧最多 {max_events} 个变化, 平均 {total_events // count}")
    print(f"  单帧最多亮格 {max_lit}/{grid_w * grid_h}")
    print(f"  数据 {size / 1024 / 1024:.2f} MB -> {OUT_BIN}")


if __name__ == "__main__":
    main()
