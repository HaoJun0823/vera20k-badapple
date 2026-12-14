# Bad Apple on Vera20k

> 用单位（坦克）在《红色警戒 2：尤里的复仇》的**小地图**上逐帧播放 Bad Apple!!，
> 展示 Vera20k 引擎的 WASM 扩展模块能力。打开地图即自动加载模块，开局静默 10 秒后开始播放。
>
> Play Bad Apple!! frame-by-frame on the **minimap** of Red Alert 2: Yuri's Revenge using
> created tank units — a demo of Vera20k's WASM extension module. The module is embedded in
> the map; after a 10-second lead-in (for setting up a recording), playback starts automatically.

**引擎 / Engine:** [Vera20k (upstream: YuriPlanet/vera20k)](https://github.com/YuriPlanet/vera20k)
· [HaoJun0823's fork (vera20k-autoplay)](https://github.com/HaoJun0823/vera20k-autoplay)

---

## 效果与原理 / How it works

一个 `rules.wasm` 模拟模块在每一帧读取预计算的 48×36 位图帧，与上一帧做**差量**：
只把"变亮"的格子创建成坦克（`create_object`）、"变暗"的格子移除（`remove`），
没变的格子完全不动。小地图把每个单位画成一个点，颜色取所属 house 的阵营色，
一格一个坦克，于是整张小地图成为一个规整的方形视频画面。

A `rules.wasm` simulation module reads a precomputed 48×36 bitmap frame each tick and applies
only the **delta** from the previous frame: cells that turned on get a tank created, cells that
turned off get their tank removed, unchanged cells are left alone. The minimap draws one unit as
one colored pixel, so the map becomes a square video screen made of tanks.

- **坐标逆变换 / Inverse projection:** RA2 地图是等距菱形格，直接按 `(rx,ry)` 铺图会旋转 45°。
  图像坐标要做 `rx = RX0 + col + row`、`ry = RY0 + row - col`，小地图上才是正方形。
  RA2 cells are isometric diamonds; the image coordinates must be transformed with
  `rx = RX0 + col + row`, `ry = RY0 + row - col` to appear square on the minimap.
- **预算 / Budget:** 每 tick 最多处理 500 个事件，超出的顺延到下一 tick；实测全程峰值约
  91,083 ops，低于地图模块 100,000 ops 预算。At most 500 events per tick; measured peak
  ~91,083 ops vs. the 100,000 ops map-module budget.
- **10 秒静默 / 10-second lead-in:** `RulesHost::frame()` 恒返回 0，不能用它计时；模块数
  `on_frame` 调用次数，前 156 tick（GameSpeed=4，约 15.6 tick/s）不创建/移除任何单位。
  改 `module/src/lib.rs` 里的 `LEAD_IN_TICKS` 可调，设为 0 即取消。
  Since `RulesHost::frame()` always returns 0, the module counts `on_frame` calls instead:
  the first 156 ticks create/remove nothing. Change `LEAD_IN_TICKS` in `module/src/lib.rs`
  (0 disables the delay).
- **防提前结束 / Avoid early defeat:** 观战模式下单位全无资产会约 91 tick 判负。两个 AI 各
  保留一个 MCV（BaseUnit，保持 `game_alive`），出生点在画面下方 `(60,75)` / `(75,60)`，
  各用 8 格 `GAWALL` 围墙围住。In spectator mode a house with no assets loses after ~91 ticks;
  each AI keeps one walled-in MCV below the picture to stay alive.

## 目录结构 / Layout

```
video/badapple.mp4           源视频 / source video (480x360, 30fps, 219s)
tools/make_frames.py         视频 -> 位图差量事件流 / video -> delta event stream
tools/make_map.py            菱形地形 + MCV waypoint + 围墙 / terrain + MCV waypoints + walls
tools/embed_wasm.py          把 wasm 嵌入地图 / embed wasm into the map
tools/lzo.py, lcw.py         LZO / LCW 编解码 / codecs
tools/verify_map.py          地图自检 / map self-check
module/src/lib.rs            WASM 模块（差量绘制 + 静默期）/ WASM module
module/src/frames.bin        预计算差量数据 / precomputed delta data
module/vendor-sdk/           自带 vera20k-sdk / vendored SDK
map/badapple.map             底图（地形 + 围墙，无 wasm）/ base map
map/badapple-playable.map    ★ 成品地图（内嵌 wasm）/ final map with embedded wasm
spawn/spawn.ini              观战遭遇战配置 / spectator skirmish settings
verify/                      独立验证器（引擎加载器 + 帧驱动）/ standalone verifier
```

> 本仓库**不包含** `run-badapple.bat`（本地启动脚本）。运行方式见下。
> This repository **does not include** the local `run-badapple.bat` launcher. See below.

## 手动启动 / Run it manually

需要有 Vera20k 可执行文件、原版 RA2/YR 资产和成品地图。在任意工作目录准备三个文件：
Prepare three files in one working directory: a Vera20k binary, retail RA2/YR assets, and the map:

1. 复制 `map/badapple-playable.map` 到工作目录，重命名为 `badapple-playable.map`。
   Copy the final map into the working directory.
2. 写 `VERA.INI`（路径带 `&` 时必须加引号 / quote paths containing `&`）：

   ```ini
   [Paths]
   GameDir="I:\SteamLibrary\steamapps\common\Command & Conquer Red Alert II"
   ImportSettings=no
   [INI]
   Profile=yr
   [VERA]
   Language=zh-CN
   ```

3. 把 `spawn/spawn.ini` 也复制到工作目录（观战 + 两个 AI，`GameSpeed=4`）。
   Copy `spawn/spawn.ini` into the working directory.
4. 启动 / Launch:

   ```bat
   set "VERA20K_GAME_DIR=I:\SteamLibrary\steamapps\common\Command & Conquer Red Alert II"
   vera20k.exe -SPAWN
   ```

开局后**立即开始录像**：约 10 秒后画面开始出现。`ESC` 退出。
Hit record right after the match starts: the picture appears after ~10 seconds. `ESC` quits.

### 观战配置要点 / Spectator settings

```ini
[Settings]
AIPlayers=2
GameSpeed=4          ; ~15 tick/s, original video speed
; 不要写 Bases=No —— 会关掉 MCV 导致提前判负
; Do NOT set Bases=No — it removes the MCVs and causes early defeat
[IsSpectator]
Multi1=yes
[SpawnLocations]
Multi2=1
Multi3=2
```

## 重新构建 / Rebuild

```bash
rustup target add wasm32-unknown-unknown
python tools/make_frames.py --grid 48x36 --fps 15 --threshold 100
cd module && cargo build --release --target wasm32-unknown-unknown && cd ..
python tools/make_map.py && python tools/verify_map.py map/badapple.map
python tools/embed_wasm.py
```

改网格尺寸时必须同步 `module/src/lib.rs` 的 `RX0/RY0`、`tools/make_map.py` 的
`GRID_W/GRID_H/RX0/RY0/Size`，否则画面错位或越界。
Changing the grid size requires updating `RX0/RY0` in `module/src/lib.rs` and
`GRID_W/GRID_H/RX0/RY0/Size` in `tools/make_map.py` together.

## 验证 / Verification

```bash
python tools/verify_map.py map/badapple.map
cd verify && cargo build --release && cd ..
./verify/target/release/verify-bad-apple.exe module/target/wasm32-unknown-unknown/release/bad_apple.wasm 0 4000
```

已实测：地图 1728 地形格 + 16 围墙格往返一致；wasm 嵌入后字节一致；
4000 tick 峰值 91,083 ops（预算 100,000）；真实 `-SPAWN` 启动日志显示
`lead-in 10s` 与 `playback starting` 相隔正好 10 秒，无 panic、无提前判负。
Verified: 1728 terrain + 16 wall cells round-trip; wasm bytes identical after embedding;
4000-tick peak 91,083 ops; real `-SPAWN` logs show the 10-second lead-in and no panic/early defeat.

## 权利声明 / Rights

本项目代码与工具以 MIT 协议发布（见 `LICENSE`）。Bad Apple!! 原作归东方 Project /
Alstroemeria Records 相关权利人所有；游戏单位、建筑、音效归 Electronic Arts 所有。
`video/badapple.mp4` 仅作为生成帧数据的输入，运行时需自备原版游戏。
The code and tools are MIT-licensed (see `LICENSE`). Bad Apple!! and its music belong to their
respective rights holders; game assets belong to Electronic Arts. The source video is included
only as input for frame generation; a retail copy of the game is required to run the demo.
