// SPDX-License-Identifier: GPL-3.0-only
// One masked R15 request. A missing board is not evidence of an elimination.
use serde_json::{json, Value};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};
use stronghold_rs::{
    coop::{cap_clone, leader::Ahead},
    env, prepjson,
    teach::put_plan,
};

// Keep exactly the frozen single-operator proposal order. No second model.
#[allow(dead_code)]
mod direct {
    include!("ark_scout_direct.rs");
    pub(super) fn proposals(g: &Game) -> Vec<Plan> {
        moves(g)
    }
}

fn schedule(alive: &[usize], pair: bool) -> Option<Vec<Vec<Vec<usize>>>> {
    let peers = alive.strip_prefix(&[0])?;
    let mut ways = vec![];
    if pair && !peers.is_empty() {
        for right in [false, true] {
            for &p in peers {
                let mut fields = vec![if right { vec![p, 0] } else { vec![0, p] }];
                let rest: Vec<_> = peers.iter().copied().filter(|x| *x != p).collect();
                if !rest.is_empty() {
                    fields.push(rest);
                }
                ways.push(fields);
            }
        }
    } else if !pair && peers.len() % 2 == 0 {
        let mut fields = vec![vec![0]];
        fields.extend(peers.chunks(2).map(|p| p.to_vec()));
        ways.push(fields);
    } else {
        return None;
    }
    Some(ways)
}

type ResultRow = (usize, usize, [f64; 4]);
fn evaluate(q: &Value, start: Instant) -> Option<Value> {
    let own = &q["own"];
    let workers = q["workers"].as_u64()? as usize;
    let full = q["full"].as_bool()?;
    let ms = q["budgetMs"].as_u64()?;
    let late = || start.elapsed() >= Duration::from_millis(ms);
    let others = q["others"].as_array()?;
    let mut life = own["lp"].as_f64()?;
    if late()
        || ms > 120000
        || !(1..=2).contains(&workers)
        || others.len() != 3
        || own["seed"] != 0x53434f55u32
        || own["round"] != 15
        || own["hidden"] != true
        || own["band"] != "band_bonus"
        || life <= 0.0
        || own["board"].as_array()?.is_empty()
        || ["rng", "pool", "stats", "diyStock", "trials"]
            .iter()
            .any(|k| own.get(*k).is_some())
    {
        return None;
    }
    let mut views = vec![own.clone()];
    let mut alive = vec![0];
    for (i, m) in others.iter().enumerate() {
        if m["alive"].as_bool()? {
            let lp = m["lp"].as_f64()?;
            if lp <= 0.0 || m["board"].as_array()?.is_empty() || m.get("pair").is_some() {
                return None;
            }
            life += lp;
            alive.push(i + 1);
        } else if m != &json!({"alive":false}) {
            return None;
        }
        // Inactive positions stay in the engine's four-slot array, with no
        // inventory, zero LP and no battle field. Never renumber survivors.
        views.push(prepjson::mate(own, m, i + 1));
    }
    let ways = schedule(&alive, own["pair"].as_bool()?)?;
    let sh = env::Shared::load_mode(None, "mode_multi_abyss");
    let root = prepjson::game(&sh, own).ok()?;
    if late() {
        return None;
    }
    let plans = direct::proposals(&root);
    let mut boards = vec![prepjson::board(&root)];
    for p in &plans[1..] {
        let mut g = cap_clone(&root);
        if !put_plan(&mut g, p) {
            return None;
        }
        boards.push(prepjson::board(&g));
    }
    let setup = start.elapsed().as_micros() as u64;
    let mut trials = vec![[None; 6]; plans.len()];
    // A reference stage must finish before its losses can schedule alternatives.
    // Each worker owns the simulator state, borrowing only immutable inputs.
    let run = |jobs: &[(usize, Vec<usize>)], wins: &[usize]| -> Option<Vec<ResultRow>> {
        let next = AtomicUsize::new(0);
        let work = || -> Option<Vec<ResultRow>> {
            let mut rows = Vec::new();
            if late() {
                return None;
            }
            let sim = env::sim_ctx();
            let mut seats = vec![];
            for (i, v) in views.iter().enumerate() {
                let mut g = prepjson::game(&sh, v).ok()?;
                g.alive = alive.contains(&i);
                seats.push(g);
            }
            let ahead = Ahead::new(&seats, &ways, Some(life), &sim);
            while let Some((i, first)) = jobs.get(next.fetch_add(1, Ordering::Relaxed)) {
                let mut test = |k| -> Option<bool> {
                    if late() {
                        return None;
                    }
                    let x = ahead.fight(&plans[*i], k, &sim)?;
                    if late() || !x.iter().all(|n| n.is_finite()) {
                        return None;
                    }
                    rows.push((*i, k, x));
                    Some(x[1] == 1.)
                };
                let mut saved = false;
                for &k in first {
                    saved |= test(k)?;
                }
                if saved {
                    for &k in wins {
                        if !test(k)? {
                            break;
                        }
                    }
                }
            }
            Some(rows)
        };
        std::thread::scope(|scope| {
            let mut handles = vec![];
            for _ in 0..workers.min(jobs.len()) {
                handles.push(
                    std::thread::Builder::new()
                        .stack_size(33554432)
                        .spawn_scoped(scope, work)
                        .ok()?,
                );
            }
            let mut results = vec![];
            for handle in handles {
                results.extend(handle.join().ok()??);
            }
            Some(results)
        })
    };
    let baseline: Vec<_> = (0..6).map(|k| (0, vec![k])).collect();
    for (_, k, x) in run(&baseline, &[])? {
        trials[0][k] = Some(x);
    }
    let (lost, mut won): (Vec<_>, Vec<_>) = (0..6).partition(|&k| trials[0][k].unwrap()[1] == 0.);
    if lost.is_empty() {
        trials.truncate(1);
        boards.truncate(1);
    } else {
        let mut jobs = vec![];
        for i in 1..plans.len() {
            if full {
                for k in 0..6 {
                    jobs.push((i, vec![k]));
                }
            } else {
                jobs.push((i, lost.clone()));
            }
        }
        if full {
            won.clear();
        }
        for (i, k, x) in run(&jobs, &won)? {
            if trials[i][k].replace(x).is_some() {
                return None;
            }
        }
    }
    if late() {
        return None;
    }
    Some(
        json!({"trials":trials,"boards":boards,"life":life,"ways":ways.len(),
                "active":alive,"setupUs":setup}),
    )
}

fn main() {
    let start = Instant::now();
    let input: Value = serde_json::from_reader(std::io::stdin().lock()).unwrap_or(Value::Null);
    let result = evaluate(&input, start);
    println!(
        "{}",
        json!({"offline":true,"result":result,"us":start.elapsed().as_micros() as u64})
    );
}
