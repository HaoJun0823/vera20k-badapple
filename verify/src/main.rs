use vera20k_wasm_ext::{
    ActionParams, Export, Fault, FindPage, Invalid, Limits, Query, SimHost, SimModule, Status,
};

/// 记录模块动作的 host：验证它逐帧 create/remove 坦克，并记录坐标。
#[derive(Default)]
struct Recorder {
    frame_no: i32,
    lookup_ok: bool,
    create_calls: i32,
    remove_calls: i32,
    other_actions: i32,
    next_handle: i64,
    logs: Vec<String>,
    cells: Vec<(i32, i32)>,
}

impl SimHost for Recorder {
    fn frame(&mut self) -> i32 { self.frame_no }
    fn random(&mut self, lo: i32, hi: i32) -> i32 { (lo + hi) / 2 }
    fn log(&mut self, line: &str) { self.logs.push(line.to_string()); }
    fn has_kind(&mut self, _table: i32, _id: i32) -> bool { false }
    fn lookup(&mut self, _kind: i32, name: &str) -> Result<(i32, Status), Invalid> {
        if name == "MTNK" { self.lookup_ok = true; Ok((42, Status::Ok)) }
        else { Ok((0, Status::NotFound)) }
    }
    fn name_of(&mut self, _kind: i32, _id: i32) -> Result<(String, Status), Invalid> {
        Ok((String::new(), Status::NotFound))
    }
    fn get(&mut self, reference: i64, prop: i32) -> Result<(i64, Status), Invalid> {
        Ok((reference * 3 + i64::from(prop), Status::Ok))
    }
    fn set(&mut self, _reference: i64, _prop: i32, _value: i64) -> Result<Status, Invalid> {
        Ok(Status::Ok)
    }
    fn find(&mut self, _query: &Query, _cap: usize) -> Result<(FindPage, Status), Invalid> {
        Ok((FindPage::default(), Status::Ok))
    }
    fn var_get(&mut self, _scope: i64, _var: i32) -> Result<(i64, Status), Invalid> {
        Ok((0, Status::Ok))
    }
    fn var_set(&mut self, _scope: i64, _var: i32, _value: i64) -> Result<Status, Invalid> {
        Ok(Status::Ok)
    }
    fn action(
        &mut self,
        kind: i32,
        target: i64,
        _params: &ActionParams,
        _text: &str,
    ) -> Result<(i64, Status), Invalid> {
        match kind {
            1008 => {
                self.create_calls += 1;
                self.next_handle += 1;
                // Cell ref: KIND_CELL | rx<<16 | ry，低 32 位解出坐标
                let cell = target as u32;
                let rx = ((cell >> 16) & 0xFFFF) as i32;
                let ry = (cell & 0xFFFF) as i32;
                self.cells.push((rx, ry));
                Ok((self.next_handle, Status::Ok))
            }
            1004 => {
                self.remove_calls += 1;
                Ok((0, Status::Ok))
            }
            _ => { self.other_actions += 1; Ok((0, Status::Ok)) }
        }
    }
}

fn main() {
    let path = std::env::args().nth(1).expect("usage: verify <module.wasm> [start] [count]");
    let bytes = std::fs::read(&path).expect("read wasm");

    let mut module = match SimModule::load(&bytes, Limits::MAP) {
        Ok(m) => m,
        Err(e) => { eprintln!("LOAD FAILED: {e:?}"); std::process::exit(1); }
    };
    println!("LOAD OK: {} bytes", bytes.len());

    let mut host = Recorder::default();
    match module.call(Export::ScenarioStart, 100_000, &mut host) {
        Ok(_) => println!("SCENARIO_START OK"),
        Err(f) => { eprintln!("SCENARIO_START FAULT: {f:?}"); std::process::exit(1); }
    }
    println!("  looked up MTNK: {}", host.lookup_ok);
    println!("  log: {:?}", host.logs);

    let start: i32 = std::env::args().nth(2).and_then(|v| v.parse().ok()).unwrap_or(100);
    let count: i32 = std::env::args().nth(3).and_then(|v| v.parse().ok()).unwrap_or(4);
    let mut max_cost: u64 = 0;
    let mut total: Result<(), Fault> = Ok(());
    for f in start..(start + count) {
        host.frame_no = f;
        let before_c = host.create_calls;
        let before_r = host.remove_calls;
        host.cells.clear();
        match module.call(Export::Frame, 500_000, &mut host) {
            Ok(cost) => {
                max_cost = max_cost.max(cost as u64);
                let nc = host.create_calls - before_c;
                let nr = host.remove_calls - before_r;
                if nc > 0 && f < start + 3 {
                    let xs: Vec<i32> = host.cells.iter().map(|c| c.0).collect();
                    let ys: Vec<i32> = host.cells.iter().map(|c| c.1).collect();
                    println!("  frame {f}: cost {cost}, create {nc}, remove {nr}, rx {}-{}, ry {}-{}",
                             xs.iter().min().unwrap_or(&0), xs.iter().max().unwrap_or(&0),
                             ys.iter().min().unwrap_or(&0), ys.iter().max().unwrap_or(&0));
                } else {
                    println!("  frame {f}: cost {cost}, create {nc}, remove {nr}");
                }
            }
            Err(fault) => { total = Err(fault); break; }
        }
    }
    if let Err(f) = total { eprintln!("FRAME FAULT: {f:?}"); std::process::exit(1); }
    println!("FRAMES OK: {count} frames, max cost {max_cost} ops (budget 500000)");
    println!("  create total: {}, remove total: {}", host.create_calls, host.remove_calls);

    if !host.lookup_ok || host.create_calls == 0 {
        eprintln!("UNEXPECTED: module did not draw anything");
        std::process::exit(1);
    }
    if max_cost > 500_000 {
        eprintln!("BUDGET EXCEEDED");
        std::process::exit(1);
    }
    println!("VERIFY: PASS");
}
