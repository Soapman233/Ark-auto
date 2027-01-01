// SPDX-License-Identifier: GPL-3.0-only
// Offline hidden-round placement search. No match seed, actual pair or outcome
// enters proposals(). Labels are computed only after all choices are recorded.
use super::*;
use crate::layout::{board_plan, moved, sig};
use crate::prepjson::{board, game, mate, state, FAR};
use crate::teach::{canon_plan, gen_local, gen_samples, put_plan, Plan};

const PROBE: u32 = 0x53434f55;
const REPEATS: usize = 6;

fn screen(c: &Coop) -> Vec<Value> {
    let mut rows = vec![];
    for (i, g) in c.seats.iter().enumerate() {
        crate::diy::put_view(seat_view(g));
        let mut v = state(g);
        if i == 0 {
            v["seed"] = json!(PROBE);
            v["uidSeq"] = json!(FAR * SEATS as u32);
            for k in ["rng", "pool", "diyStock", "stats"] {
                v.as_object_mut().unwrap().remove(k);
            }
            rows.push(v);
        } else {
            v["level"] = v["shop"]["level"].clone();
            let mut peer = mate(&rows[0], &v, i);
            peer["alive"] = json!(g.alive);
            rows.push(peer);
        }
    }
    rows
}

fn proposals(g: &Game) -> Vec<(&'static str, Plan)> {
    let start = board_plan(g);
    let mut out = vec![("keep", start.clone())];
    let mut seen = vec![sig(&start)];
    // Keep every UID, including summons. Do not change hand, gear or roster.
    let mut add = |kind, p: Plan| {
        let key = sig(&p);
        if p.len() != start.len()
            || !start.iter().all(|x| p.iter().any(|y| x.0 == y.0))
            || seen.contains(&key)
        {
            return false;
        }
        let mut trial = cap_clone(g);
        if !put_plan(&mut trial, &p) || sig(&board_plan(&trial)) != key {
            return false;
        }
        seen.push(key);
        out.push((kind, p));
        true
    };
    // One high-probability move per operator, directly to an empty tile.
    let mut local = gen_local(&mut cap_clone(g), &start).unwrap_or_default();
    local.sort_by(|a, b| b.2.total_cmp(&a.2));
    let mut used = vec![];
    for (uid, dest, _) in local {
        let Some((pos, dir)) = dest else { continue };
        if used.contains(&uid)
            || start.iter().any(|x| x.1 == pos)
            || !g
                .board
                .v
                .iter()
                .any(|x| x.1.uid == uid && x.1.kind == Kind::Chess)
        {
            continue;
        }
        let mut p = start.clone();
        *p.iter_mut().find(|x| x.0 == uid).unwrap() = (uid, pos, dir);
        if add("single", p) {
            used.push(uid);
            if used.len() == 4 {
                break;
            }
        }
    }
    let mut wide = 0;
    for p in gen_samples(&mut cap_clone(g), 12) {
        if add("formation", canon_plan(g, &p)) {
            wide += 1;
            if wide == 6 {
                break;
            }
        }
    }
    out
}

fn forecast(
    sh: &Shared,
    rows: &[Value],
    lp: f64,
    sim: &SimCtx,
) -> Vec<(&'static str, Plan, Vec<[f64; 4]>)> {
    let seats = rows
        .iter()
        .enumerate()
        .map(|(i, row)| {
            let mut g = game(sh, row).unwrap();
            g.alive = i == 0 || row["alive"] == true;
            g
        })
        .collect::<Vec<_>>();
    let peers: Vec<_> = (1..SEATS).filter(|&i| seats[i].alive).collect();
    let mut ways = vec![];
    // The map tells us solo vs pair. Marginalize over partners AND sides.
    if rows[0]["pair"] == true && !peers.is_empty() {
        for right in [false, true] {
            for &j in &peers {
                let mut fields = vec![if right { vec![j, 0] } else { vec![0, j] }];
                let rest: Vec<_> = peers.iter().copied().filter(|x| *x != j).collect();
                if !rest.is_empty() {
                    fields.push(rest);
                }
                ways.push(fields);
            }
        }
    } else {
        let mut fields = vec![vec![0]];
        fields.extend(peers.chunks(2).map(|p| p.to_vec()));
        ways.push(fields);
    }
    let ahead = leader::Ahead::new(&seats, &ways, Some(lp), sim);
    let g = &seats[0];
    let trials = |p: &Plan| {
        (0..REPEATS)
            .map(|k| ahead.fight(p, k, sim))
            .collect::<Option<Vec<_>>>()
    };
    let start = board_plan(g);
    let Some(base) = trials(&start) else {
        return vec![];
    };
    if base.iter().all(|x| x[1] == 1.) {
        return vec![("keep", start, base)];
    }
    crate::diy::put_view(seat_view(g));
    let plans = proposals(g);
    let mut results = vec![("keep", start, base)];
    for (kind, p) in plans.into_iter().skip(1) {
        if let Some(x) = trials(&p) {
            results.push((kind, p, x));
        }
    }
    results
}

pub(super) fn run<'d>(sh: &Shared, c: &mut Coop<'d>, sim: &SimCtx, lp: f64) -> Vec<Game<'d>> {
    let g = &c.seats[0];
    let mode = std::env::var("ARK_SCOUT").unwrap();
    if !g.alive || !g.board.v.iter().any(|p| p.1.kind == Kind::Chess) {
        eprintln!("ARK_SCOUT_SKIP absent");
        return vec![];
    }
    assert!(no_autosell() && leader::cfg().is_none());
    assert_eq!(g.band_id.as_deref(), Some("band_bonus"));
    let start = std::time::Instant::now();
    let saved = crate::diy::take_view();
    let trials = forecast(sh, &screen(c), lp, sim);
    crate::diy::put_view(seat_view(g));
    let base = board_plan(g);
    let mut choices = vec![];
    let mut rows = vec![];
    for (kind, p, probes) in trials {
        let mut copy = cap_clone(g);
        if kind != "keep" && !put_plan(&mut copy, &p) {
            continue;
        }
        assert_eq!(sig(&board_plan(&copy)), sig(&p));
        rows.push(
            json!({"kind":kind, "moved":moved(&p,&base), "board":board(&copy), "trials":probes}),
        );
        choices.push(copy);
    }
    if !choices.is_empty() {
        assert_eq!(rows[0]["board"], board(g));
        eprintln!("ARK_SCOUT {}", json!({"life":lp,"options":rows}));
        eprintln!("ARK_SCOUT_US {}", start.elapsed().as_micros());
        if mode != "observe" && mode != "labels" {
            let slot = mode.parse::<usize>().unwrap();
            assert!(slot > 0);
            c.seats[0] = cap_clone(&choices[slot]);
        }
        eprintln!("ARK_BOARD {}", board(&c.seats[0]));
    } else {
        eprintln!("ARK_SCOUT_SKIP illegal");
    }
    crate::diy::put_view(saved);
    if mode == "labels" {
        choices
    } else {
        vec![]
    }
}
