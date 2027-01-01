// SPDX-License-Identifier: GPL-3.0-only
// One offline request. Rebuild the four seats from masked observations, share
// no mutable game between threads, and abandon the whole answer on timeout.
use serde_json::{json, Value};
use std::sync::mpsc;
use std::time::Instant;
use stronghold_rs::{
    coop::{cap_clone, leader::Ahead},
    env,
    game::{Game, Kind},
    layout::{board_plan, sig},
    prepjson,
    teach::{gen_local, put_plan, Plan},
};

fn moves(g: &Game) -> Vec<Plan> {
    let original = board_plan(g);
    let mut plans = vec![original.clone()];
    let mut used = vec![];
    let mut rows = gen_local(&mut cap_clone(g), &original).expect("No local proposal model");
    rows.sort_by(|a, b| b.2.total_cmp(&a.2));
    for (uid, dest, _) in rows {
        let Some((key, dir)) = dest else { continue };
        if used.contains(&uid)
            || original.iter().any(|x| x.1 == key)
            || !g
                .board
                .v
                .iter()
                .any(|x| x.1.uid == uid && x.1.kind == Kind::Chess)
        {
            continue;
        }
        let mut p = original.clone();
        *p.iter_mut().find(|x| x.0 == uid).unwrap() = (uid, key, dir);
        let mut clone = cap_clone(g);
        if put_plan(&mut clone, &p) && sig(&board_plan(&clone)) == sig(&p) {
            plans.push(p);
            used.push(uid);
            if plans.len() == 5 {
                break;
            }
        }
    }
    plans
}

fn evaluate(q: &Value, start: Instant) -> Option<Value> {
    let own = &q["own"];
    let threads = q["workers"].as_u64()? as usize;
    let budget = q["budgetMs"].as_u64()? as u128;
    let late = || start.elapsed().as_millis() >= budget;
    if late()
        || !(1..=4).contains(&threads)
        || own["seed"] != 0x53434f55u32
        || own["round"] != 15
        || own["hidden"] != true
        || own["pair"] != true
        || own["band"] != "band_bonus"
        || q["others"].as_array()?.len() != 3
    {
        return None;
    }
    let sh = env::Shared::load_mode(None, "mode_multi_abyss");
    let mut views = vec![own.clone()];
    for (j, m) in q["others"].as_array()?.iter().enumerate() {
        views.push(prepjson::mate(own, m, j + 1));
    }
    if views.iter().any(|x| x["lp"].as_f64().unwrap_or(0.) <= 0.) || late() {
        return None;
    }
    let life: f64 = views.iter().map(|x| x["lp"].as_f64().unwrap()).sum();
    let mut ways = vec![];
    for right in [false, true] {
        for i in 1..4 {
            ways.push(vec![
                if right { vec![i, 0] } else { vec![0, i] },
                (1..4).filter(|&j| j != i).collect(),
            ]);
        }
    }
    let root = prepjson::game(&sh, own).ok()?;
    let plans = moves(&root);
    let boards = plans
        .iter()
        .map(|p| {
            let mut g = cap_clone(&root);
            if p != &plans[0] {
                assert!(put_plan(&mut g, p));
            }
            prepjson::board(&g)
        })
        .collect::<Vec<_>>();
    let setup = start.elapsed().as_micros() as u64;
    let (send, receive) = mpsc::channel();
    let mut jobs = vec![];
    let mut inputs = vec![];
    for _ in 0..threads {
        let (a, b) = mpsc::channel::<(usize, Vec<usize>, Vec<usize>)>();
        jobs.push(a);
        inputs.push(b);
    }
    // The worker owns a simulation context. Reuse it across the two stages.
    let work = |rx: mpsc::Receiver<(usize, Vec<usize>, Vec<usize>)>,
                tx: mpsc::Sender<(usize, Vec<(usize, [f64; 4])>)>| {
        let sim = env::sim_ctx();
        let seats = views
            .iter()
            .map(|v| prepjson::game(&sh, v).unwrap())
            .collect::<Vec<_>>();
        let ahead = Ahead::new(&seats, &ways, Some(life), &sim);
        for (index, lost, won) in rx {
            let mut data = vec![];
            for k in lost {
                if late() {
                    return;
                }
                let Some(x) = ahead.fight(&plans[index], k, &sim) else {
                    return;
                };
                data.push((k, x));
            }
            if index != 0 && data.iter().any(|x| x.1[1] == 1.) {
                for k in won {
                    if late() {
                        return;
                    }
                    let Some(x) = ahead.fight(&plans[index], k, &sim) else {
                        return;
                    };
                    data.push((k, x));
                    if x[1] == 0. {
                        break;
                    }
                }
            }
            if tx.send((index, data)).is_err() {
                return;
            }
        }
    };
    let rows = std::thread::scope(|scope| {
        for input in inputs {
            let tx = send.clone();
            std::thread::Builder::new()
                .stack_size(33554432)
                .spawn_scoped(scope, move || work(input, tx))
                .unwrap();
        }
        drop(send);
        let mut results = vec![vec![None; 6]; plans.len()];
        let mut group = |targets: Vec<(usize, Vec<usize>, Vec<usize>)>| -> Option<()> {
            let n = targets.len();
            for (j, t) in targets.into_iter().enumerate() {
                jobs[j % threads].send(t).ok()?;
            }
            for _ in 0..n {
                let remaining = budget.saturating_sub(start.elapsed().as_millis());
                let (index, vals) = receive
                    .recv_timeout(std::time::Duration::from_millis(remaining as u64))
                    .ok()?;
                for (k, x) in vals {
                    if results[index][k].replace(x).is_some() {
                        return None;
                    }
                }
            }
            Some(())
        };
        group((0..6).map(|k| (0, vec![k], vec![])).collect())?;
        drop(group);
        let (lost, won): (Vec<_>, Vec<_>) = (0..6).partition(|&k| results[0][k].unwrap()[1] == 0.);
        if !lost.is_empty() {
            for i in 1..plans.len() {
                jobs[(i - 1) % threads]
                    .send((i, lost.clone(), won.clone()))
                    .ok()?;
            }
        }
        drop(jobs);
        if !lost.is_empty() {
            for _ in 1..plans.len() {
                let left = budget.saturating_sub(start.elapsed().as_millis());
                let (i, values) = receive
                    .recv_timeout(std::time::Duration::from_millis(left as u64))
                    .ok()?;
                for (k, x) in values {
                    if results[i][k].replace(x).is_some() {
                        return None;
                    }
                }
            }
        }
        Some(results)
    })?;
    if late() {
        return None;
    }
    Some(json!({"trials":rows,"life":life,"boards":boards,"setupUs":setup}))
}

fn main() {
    let t = Instant::now();
    let input: Value = serde_json::from_reader(std::io::stdin().lock()).unwrap();
    let result = evaluate(&input, t);
    println!(
        "{}",
        json!({"result":result,"us":t.elapsed().as_micros() as u64,"offline":true})
    );
}
