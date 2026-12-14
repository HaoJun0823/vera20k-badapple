# Bad Apple on Vera20k

> 用单位（坦克）在《红色警戒 2：尤里的复仇》的**小地图**上逐帧播放 Bad Apple!!，
> 展示 Vera20k 引擎的 WASM 扩展模块能力。96×72 网格、90 fps、Bayer 灰阶抖动；
> 开局静默 10 秒后自动播放，方便先开录像。
>
> Play Bad Apple!! frame-by-frame on the **minimap** of Red Alert 2: Yuri's Revenge using
> created tank units — a demo of Vera20k's WASM extension module. 96×72 grid at 90 fps with
> Bayer-dithered grays; after a 10-second lead-in (for setting up a recording), playback starts.

**引擎 / Engine:** [Vera20k (upstream: YuriPlanet/vera20k)](https://github.com/YuriPlanet/vera20k)
· [HaoJun0823's fork (vera20k-autoplay)](https://github.com/HaoJun0823/vera20k-autoplay)

---

## 效果与原理 / How it works

一个 `rules.wasm` 模拟模块在每一 tick 读取预计算的 96×72 位图帧，与上一帧做**差量**：
只把"变亮"的格子创建成坦克（`create_object`）、"变暗"的格子移除（`remove`），
没变的格子完全不动。小地图把每个单位画成一个点，一格一个坦克，整张小地图成为规整方形画面。

A `rules.wasm` simulation module reads a precomputed 96×72 bitmap frame each tick and applies
only the **delta** from the previous frame: cells that turned on get a tank created, cells that
turned off get their tank removed, unchanged cells are left alone. The minimap draws one unit as
one pixel, so the map becomes a square video screen made of tanks.

- **灰阶抖动 / Dithered gray:** 4×4 Bayer 阈值矩阵把灰度转成黑白点阵，暗部点稀、亮部点密，
  肉眼看到灰阶，而单位成本不变。A 4×4 Bayer matrix turns gray levels into sparse/dense
  black-white dot patterns — perceived grayscale at no extra unit cost.
- **坐标逆变换 / Inverse projection:** RA2 地图是等距菱形格，图像坐标要做
  `rx = RX0 + col + row`、`ry = RY0 + row - col`，小地图上才是正方形。
  Image coordinates use `rx = RX0 + col + row`, `ry = RY0 + row - col` to appear square.
- **吞吐 / Throughput:** `GameSpeed=8` 是引擎隐藏的 **90 tick/s** 预设（菜单不显示但 spawn
  校验接受）；mod 的 `rulesmd.ini` 用 `[VeraWasm] MapBudget=500000` 把地图模块预算提到上限。
  每 tick 最多 3000 事件（实测峰值 480,048 ops），超出的顺延下一 tick。
  `GameSpeed=8` is VERA's hidden **90 TPS** preset; a minimal mod sets
  `[VeraWasm] MapBudget=500000`. At most 3000 events/tick (measured peak 480,048 ops).
- **10 秒静默 / 10-second lead-in:** `RulesHost::frame()` 恒返回 0，模块数 `on_frame` 调用次数，
  前 900 tick（90 tick/s，精确 10 秒）不创建/移除任何单位。改 `LEAD_IN_TICKS` 可调，0 取消。
  The module counts `on_frame` calls: the first 900 ticks create/remove nothing.
- **防提前结束 / Avoid early defeat:** 两个 AI 各保留一个 MCV（BaseUnit）在画面下方
  `(130,130)` / `(150,110)`，各用 8 格 `GAWALL` 围墙围住。不要写 `Bases=No`。
  Each AI keeps one walled-in MCV below the picture. Never set `Bases=No`.

## 目录结构 / Layout

```
video/badapple.mp4           仓库内源视频 / bundled source video (480x360, 30fps, 219s)
Mods/badapple-budget/        最小 mod：原版 rulesmd.ini + MapBudget=500000
                             minimal mod: retail rulesmd.ini + budget override
tools/make_frames.py         4K 原片 -> Bayer 抖动差量事件流 / video -> dithered deltas
tools/make_map.py            菱形地形 + MCV waypoint + 围墙 / terrain + MCV + walls
tools/embed_wasm.py          把 wasm 嵌入地图 / embed wasm into the map
tools/lzo.py, lcw.py         LZO / LCW 编解码 / codecs
tools/verify_map.py          地图自检 / map self-check
module/src/lib.rs            WASM 模块（差量绘制 + 静默期）/ WASM module
module/src/frames.bin        预计算差量数据（2.93 MB）/ precomputed delta data
module/vendor-sdk/           自带 vera20k-sdk / vendored SDK
map/badapple.map             底图（地形 + 围墙，无 wasm）/ base map
map/badapple-playable.map    ★ 成品地图（内嵌 wasm，4.6 MB）/ final map
spawn/spawn.ini              观战遭遇战配置（GameSpeed=8）/ spectator settings
verify/                      独立验证器 / standalone verifier
```

> 本仓库**不包含** `run-badapple.bat`，也不包含外部 4K 原片。运行方式见下。
> No local launcher or external 4K source video is included. See below.

## 手动启动 / Run it manually

需要 Vera20k 可执行文件、原版 RA2/YR 资产、成品地图和 mod 目录。在同一工作目录准备：

1. 复制 `map/badapple-playable.map` 到工作目录，并重命名为 `badapple-playable.map`。
2. 把整个 `Mods/badapple-budget/` 目录复制到工作目录下（**必需**，否则预算退回 100k）。
   `Mods/` 含原版 `rulesmd.ini`（EA 版权），**未随仓库发布**；用 Vera20k 的
   `cargo run --bin extract-ini <RA2_DIR>` 从游戏导出 `ini/rulesmd.ini`，复制到
   `Mods/badapple-budget/`，再在末尾追加：

   ```ini
   [VeraWasm]
   Api=1.0
   MapBudget=500000
   ```

   Copy the whole `Mods/badapple-budget/` folder (required or budget falls back to 100k).
   `Mods/` is not published (retail rulesmd.ini is EA copyrighted): export it with Vera20k's
   `cargo run --bin extract-ini <RA2_DIR>`, then append the `[VeraWasm]` lines above.
3. 写 `VERA.INI`（路径带 `&` 时必须加引号）：

   ```ini
   [Paths]
   GameDir="I:\SteamLibrary\steamapps\common\Command & Conquer Red Alert II"
   ImportSettings=no
   Mod=badapple-budget
   [INI]
   Profile=yr
   [VERA]
   Language=zh-CN
   ```

4. 把 `spawn/spawn.ini` 复制到工作目录（观战 + 两个 AI，`GameSpeed=8`）。
5. 启动：

   ```bat
   set "VERA20K_GAME_DIR=I:\SteamLibrary\steamapps\common\Command & Conquer Red Alert II"
   vera20k.exe -SPAWN
   ```

开局后**立即开始录像**：约 10 秒后画面开始出现。`ESC` 退出。
Hit record right after the match starts: the picture appears after ~10 seconds.

### 观战配置要点 / Spectator settings

```ini
[Settings]
AIPlayers=2
GameSpeed=8          ; 90 tick/s (hidden VERA preset)
; 不要写 Bases=No —— 会关掉 MCV 导致提前判负
[IsSpectator]
Multi1=yes
[SpawnLocations]
Multi2=1
Multi3=2
```

## 重新构建 / Rebuild

需要外部 4K 原片（`G:/Downloads/Bad Apple but it's in 4k 60fps.mp4`，可用 `--source` 指定）。

```bash
rustup target add wasm32-unknown-unknown
python tools/make_frames.py --source "G:/Downloads/Bad Apple but it's in 4k 60fps.mp4" \
    --grid 96x72 --fps 90 --dither bayer
cd module && cargo build --release --target wasm32-unknown-unknown && cd ..
python tools/make_map.py && python tools/verify_map.py map/badapple.map
python tools/embed_wasm.py
```

改网格尺寸时必须同步 `module/src/lib.rs` 的 `RX0/RY0`、`tools/make_map.py` 的
`GRID_W/GRID_H/RX0/RY0/W/H`，否则画面错位或越界。雷达画布要求地形最大 `rx-ry == W-5`。

## 验证 / Verification

```bash
python tools/verify_map.py map/badapple.map
cd verify && cargo build --release && cd ..
./verify/target/release/verify-bad-apple.exe module/target/wasm32-unknown-unknown/release/bad_apple.wasm 0 20620
```

已实测：6912 地形格 + 16 围墙格往返一致；全片 20,620 tick 峰值 480,048 ops（预算 500,000）；
真实 `-SPAWN` 启动日志显示 mod 加载、`lead-in 10s` 与 `playback starting` 相隔正好 10 秒，
无 panic、无判负。Verified: 6912 terrain + 16 wall cells; 20,620-tick peak 480,048 ops
vs 500,000 budget; real launch logs show the mod, 10-second lead-in, and no panic/defeat.

## 权利声明 / Rights

本项目代码与工具以 MIT 协议发布（见 `LICENSE`）。Bad Apple!! 原作归东方 Project /
Alstroemeria Records 相关权利人所有；游戏单位、建筑、音效归 Electronic Arts 所有。
`video/badapple.mp4` 仅作为生成帧数据的输入，运行时需自备原版游戏。
The code and tools are MIT-licensed. Bad Apple!! belongs to its rights holders; game assets
belong to Electronic Arts. The bundled video is only frame-generation input.
