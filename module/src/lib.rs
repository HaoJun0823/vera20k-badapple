//! Bad Apple!! — 在 Vera20k 的小地图上用坦克单位逐帧"画"出来。
//!
//! ## 为什么用小地图 + 坦克
//!
//! 小地图把每个单位画成一个点，点的颜色来自所属 house 的阵营色。坦克在小
//! 地图上稳定占一个像素点，步兵会成群堆叠、笔触很稀，所以用坦克当像素。
//!
//! ## 坐标：菱形 → 正方形
//!
//! RA2 地图是等距菱形格。引擎的小地图投影（`CellToRadarPixel`）是
//!   小地图 x = cell.rx - cell.ry
//!   小地图 y = cell.rx + cell.ry
//! 所以直接把图像的 (col,row) 塞进 (rx,ry) 会让画面旋转 45°变成菱形。
//! 正确的逆变换是：
//!   rx = RX0 + col + row
//!   ry = RY0 + row - col
//! 这样相邻图像像素 (col+1,row) → 地形格 (rx+1,ry-1)，小地图 x 恰好 +2；
//! (col,row+1) → (rx+1,ry+1)，小地图 y 恰好 +2。画面在小地图上是正方形。
//!
//! 地形也在生成器里按这个菱形范围铺，小地图边界由地形格决定，
//! 于是画面能几乎铺满整个小地图。
//!
//! ## 预算
//!
//! 帧差量由 `make_frames.py` 离线算好：每帧只列出变化的格子，模块不再
//! 扫描整张图。切掉全图扫描后，每帧成本只跟"这一帧变了多少格"有关。

#![no_std]

use vera20k_sdk::prelude::*;

mod frame_data;
use frame_data::{CELLS, FRAME_COUNT, GRID_H, GRID_W};

/// 编译期嵌入的差量事件流（格式见 tools/make_frames.py）。
const FRAMES: &[u8] = include_bytes!("frames.bin");

/// 二进制布局：3 个 u32 头 + FRAME_COUNT 个 u32 offset + FRAME_COUNT 个 u16 count
const HEADER: usize = 12;
const OFFSET_BASE: usize = HEADER;
const COUNT_BASE: usize = OFFSET_BASE + FRAME_COUNT as usize * 4;
const EVENT_BASE: usize = COUNT_BASE + FRAME_COUNT as usize * 2;

/// 图像格 (0,0) 落在地形格上的位置。生成器用同一个值铺地形，必须一致。
/// 96x72 画面，地图 100x90：diff∈[-95,95] 贴在 W-5=95 上，雷达画布正好对齐。
const RX0: u16 = 8;
const RY0: u16 = 103;

/// 每帧最多处理多少个事件。实测 create~121 ops、remove~157 ops，
/// 3000 事件最坏约 471k，稳压 500k 预算。超过的留到下一 tick 续画。
const MAX_EVENTS_PER_TICK: usize = 3000;

/// 开局静默期（sim tick 数）。GameSpeed=8 = 90 tick/s，精确 10 秒。
/// 引擎的 frame() 在 sim 模块里恒返回 0，不能用来计时，只能数 on_frame 次数。
/// 设成 0 即取消延迟。
const LEAD_IN_TICKS: u32 = 900;

/// 坦克类型：各版本 RA2/YR 都有。
const PIXEL_NAME: &str = "MTNK";

/// 颜色用哪个 house：见 spawn.ini 里的 HouseColors 配置。
const HOUSE: House = House::from_index(0);

/// 每格当前坦克句柄（0 = 空），跨帧保留做差量。
static mut HANDLES: [i64; CELLS] = [0; CELLS];
/// 坦克类型 id，-1 表示查不到。
static mut PIXEL_ID: i32 = -1;
/// 事件表是否完整加载。
static mut DATA_OK: bool = false;
/// 播放头：当前正在绘制的视频帧。与游戏帧号解耦，重帧会多占几个 tick。
static mut PLAYHEAD: u32 = 0;
/// 当前视频帧已处理到的事件下标（跨 tick 续接）。
static mut EVENT_POS: usize = 0;
/// on_frame 累计计数，用于开局静默期。
static mut TICKS_SEEN: u32 = 0;

fn handles() -> &'static mut [i64; CELLS] {
    // SAFETY: 模拟模块单线程、每帧独占调用，不存在并发别名。
    unsafe { &mut *core::ptr::addr_of_mut!(HANDLES) }
}

fn u32_at(off: usize) -> u32 {
    u32::from_le_bytes([
        FRAMES[off],
        FRAMES[off + 1],
        FRAMES[off + 2],
        FRAMES[off + 3],
    ])
}

fn u16_at(off: usize) -> u16 {
    u16::from_le_bytes([FRAMES[off], FRAMES[off + 1]])
}

/// 图像格 → 地形格：等距投影的正方形网格逆变换。
fn cell_at(col: u16, row: u16) -> Cell {
    Cell::at(RX0 + col + row, RY0 + row - col)
}

/// 给每个非本地 house 在地图角落放一个建筑，避免 Short Game 把它们判负。
/// spawn 模式下地图 [Structures] 的 owner 名解析不可靠，用 SDK 的 create_object
/// 直接按 house 索引建，稳定得多。
fn seed_ai_bases() {
    let kind = match lookup(NameKind::TechnoType, "GAPOWR") {
        Ok(id) if id >= 0 => TypeRef::new(NameKind::TechnoType, id),
        _ => {
            log("bad-apple: GAPOWR not found, skip base seeding");
            return;
        }
    };
    // house 数组索引 1..=7；0 是观战者/本地 house。
    // 建筑必须放在 playfield 内且有地形格（56 < rx+ry <= 222, |rx-ry| < 48，
    // 且落在画面菱形 5..87 内）。选画面四角最边缘，只占 1-2 个像素。
    let spots: [(u16, u16); 7] = [
        (5, 52), (52, 5), (6, 53), (53, 6), (7, 54), (54, 7), (5, 53),
    ];
    let mut buf = [0i64; 16];
    let mut after = 0i64;
    let mut seeded = 0usize;
    let mut houses_seen = 0usize;
    loop {
        let mut find = Find::houses();
        let (n, next) = match find.page(&mut buf, after) {
            Ok(v) => v,
            Err(_) => {
                log("bad-apple: house find error");
                break;
            }
        };
        houses_seen += n;
        if n == 0 {
            break;
        }
        for &h in &buf[..n] {
            let house = House(h);
            let idx = (h & !(1i64 << 47)) as usize;
            // idx 0 是观战者/本地 house，不需要资产。
            if idx == 0 {
                continue;
            }
            if let Some(&(bx, by)) = spots.get(seeded) {
                match Action::create_object(Cell::at(bx, by), kind, house) {
                    Ok(_) => {
                        seeded += 1;
                        log("bad-apple: base ok");
                    }
                    Err(_) => log("bad-apple: base refused"),
                }
            }
        }
        if next == 0 {
            break;
        }
        after = next;
    }
    if houses_seen <= 1 {
        log("bad-apple: only one house found");
    } else if houses_seen <= 3 {
        log("bad-apple: 2-3 houses found");
    } else {
        log("bad-apple: many houses found");
    }
    if seeded == 0 {
        log("bad-apple: NO base seeded");
    } else if seeded == 1 {
        log("bad-apple: 1 base seeded");
    } else if seeded == 2 {
        log("bad-apple: 2 bases seeded");
    } else {
        log("bad-apple: 3+ bases seeded");
    }
}

fn start() {
    unsafe {
        PIXEL_ID = lookup(NameKind::TechnoType, PIXEL_NAME).unwrap_or(-1);
    }
    handles().fill(0);
    unsafe {
        TICKS_SEEN = 0;
        PLAYHEAD = 0;
        EVENT_POS = 0;
    }
    // MCV 由引擎开局按 waypoint 生成（spawn 的 Bases 默认开启），
    // 它本身是 BaseUnit，能让 AI house 保持 game_alive，避免 Short Game 判负。
    // 出生点已在画面菱形之外，无需再用 create_object 塞建筑（那会被 refused）。

    let ok = FRAMES.len() >= EVENT_BASE
        && u32_at(0) == FRAME_COUNT
        && u32_at(4) == GRID_W as u32
        && u32_at(8) == GRID_H as u32;
    unsafe { DATA_OK = ok };

    if !ok {
        log("bad-apple: frame data invalid");
    } else if unsafe { PIXEL_ID } < 0 {
        log("bad-apple: pixel tank not found");
    } else {
        log("bad-apple: ready (square minimap grid)");
    }
}

fn tick() {
    if unsafe { !DATA_OK || PIXEL_ID < 0 } {
        return;
    }
    unsafe {
        // 开局静默期：只数 tick，不创建/移除任何单位。方便先开录像再播放。
        TICKS_SEEN = TICKS_SEEN.saturating_add(1);
        if LEAD_IN_TICKS > 0 && TICKS_SEEN <= LEAD_IN_TICKS {
            if TICKS_SEEN == 1 {
                log("bad-apple: lead-in 10s, press record now");
            }
            if TICKS_SEEN == LEAD_IN_TICKS {
                log("bad-apple: lead-in done, playback starting");
            }
            return;
        }

        let fi = (PLAYHEAD % FRAME_COUNT) as usize;
        let start_evt = u32_at(OFFSET_BASE + fi * 4) as usize;
        let count = u16_at(COUNT_BASE + fi * 2) as usize;
        if start_evt + count * 2 > FRAMES.len() {
            return;
        }

        let kind = TypeRef::new(NameKind::TechnoType, PIXEL_ID);
        let slots = &mut *core::ptr::addr_of_mut!(HANDLES);

        // 每 tick 最多处理 MAX_EVENTS_PER_TICK 个事件；没处理完的留到下一 tick。
        let limit = if count < EVENT_POS + MAX_EVENTS_PER_TICK {
            count
        } else {
            EVENT_POS + MAX_EVENTS_PER_TICK
        };
        for i in EVENT_POS..limit {
            // 事件打包成 u16: cell<<1 | op，省一半体积（地图文件有 8 MiB 上限）。
            let packed = u16_at(EVENT_BASE + (start_evt + i) * 2);
            let cell = (packed >> 1) as usize;
            let op = (packed & 1) as u8;
            if cell >= CELLS {
                continue;
            }
            let handle = slots[cell];
            if op == 1 {
                if handle == 0 {
                    let col = (cell % GRID_W as usize) as u16;
                    let row = (cell / GRID_W as usize) as u16;
                    if let Ok(obj) = Action::create_object(cell_at(col, row), kind, HOUSE) {
                        slots[cell] = obj.0;
                    }
                }
            } else if handle != 0 {
                let _ = Action::remove(Techno(handle));
                slots[cell] = 0;
            }
        }

        if limit >= count {
            PLAYHEAD = PLAYHEAD.wrapping_add(1);
            EVENT_POS = 0;
        } else {
            EVENT_POS = limit;
        }
    }
}

vera20k_sdk::on_scenario_start!(start);
vera20k_sdk::on_frame!(tick);
