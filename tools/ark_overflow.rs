// SPDX-License-Identifier: GPL-3.0-only
// Greedy four-seat simulator only. Preserve automatic cleanup and the upstream step cap.
use crate::econ::cands::{Act, Cand, T_EQUIP, T_SELL};
use crate::econ::tokens::{Toks, TI, TY_ITEM, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::OnceLock;
use std::time::Instant;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Move {
    round: i64,
    step: usize,
    count: usize,
    expected: usize,
    alternative: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    seed: u32,
    first: Move,
    code: u16,
    family: [u16; 2],
    slot: usize,
}

static PLAN: OnceLock<Plan> = OnceLock::new();

// Version v3_1_1 item vocabulary. Ordinary / upgraded ticket and communicator.
fn grant(c: &Cand) -> usize {
    if c.t != T_EQUIP {
        return 0;
    }
    match c.i {
        17 | 25 => 1,
        18 | 26 => 2,
        _ => 0,
    }
}

fn choose(cands: &[Cand], logits: &[f32], room: Option<(usize, usize)>) -> usize {
    let mut best = None;
    for (j, c) in cands.iter().enumerate() {
        if c.t > T_EQUIP || c.t == T_SELL {
            continue;
        }
        let n = grant(c);
        if n != 0 && room.is_some_and(|(free, temp)| free < n + temp) {
            continue;
        }
        // Strict comparison preserves the earliest candidate in a tie.
        if best.is_none_or(|k: usize| logits[j] > logits[k]) {
            best = Some(j);
        }
    }
    best.expect("no legal alternative")
}

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize, greedy: bool,
    tokens: Option<&Toks>, cands: &[Cand], logits: &[f32], a: usize, logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let p = PLAN.get_or_init(|| {
        let text = std::env::var("ARK_BUY_RETAIN").expect("offline replay required");
        let parsed: Plan = serde_json::from_str(&text).expect("invalid retention plan");
        assert!((10..=12).contains(&parsed.first.round));
        assert!(parsed.family[0] != parsed.family[1] && !parsed.family.contains(&0));
        assert!(parsed.family.contains(&parsed.code));
        parsed
    });
    assert_eq!(p.seed, seed);
    let m = &p.first;
    let sale = cands[a].t == T_SELL && p.family.contains(&cands[a].a);
    if step < m.step || (step > m.step && (round > 14 || (!sale && grant(&cands[a]) == 0))) {
        return (a, logp);
    }
    let start = Instant::now();
    assert!(greedy && phase == "econ" && (m.round..=14).contains(&round));
    assert!(logits.len() == cands.len() && logits.iter().all(|v| v.is_finite()));
    assert_eq!(cands.iter().filter(|c| c.act == Act::End).count(), 1, "unique End required");
    let tok = tokens.expect("missing seat observation");
    let (proposed, uid, copies, code, zone) = if step == m.step {
        assert!(round == m.round && cands.len() == m.count && a == m.expected);
        assert_eq!(cands[a].act, Act::Refresh);
        assert_eq!(cands[m.alternative].act, Act::Buy(p.slot));
        assert_eq!(cands[m.alternative].a, p.code);
        (m.alternative, 0, 0, p.code, 0)
    } else {
        let mut same = tok.i.chunks_exact(TI)
            .filter(|u| u[0] == TY_UNIT && p.family.contains(&(u[1] as u16)));
        let Some(held) = same.next() else {
            assert!(!sale, "sale without a held copy");
            return (a, logp);
        };
        let code = held[1] as u16;
        let zone = held[11];
        assert!((1..=3).contains(&zone));
        if sale {
            let Act::Sell(uid) = cands[a].act else { panic!("unit sale required") };
            let ptr = usize::try_from(tok.ptr[a][0]).expect("missing sale source") * TI;
            assert!(uid > 0 && ptr > 0 && tok.ptr[a][1] == -1 && tok.i[ptr] == TY_UNIT);
            assert_eq!(tok.i[ptr + 1] as u16, cands[a].a);
            if same.next().is_some() {
                return (a, logp);
            }
            assert!(code == cands[a].a && zone == tok.i[ptr + 11]);
            (choose(cands, logits, None), uid, 1, code, zone)
        } else {
            if same.next().is_some() || zone != 2 {
                return (a, logp);
            }
            (a, 0, 1, code, zone)
        }
    };
    let mid = Instant::now();
    let n = grant(&cands[proposed]);
    let mut next = proposed;
    let mut risk = None;
    if n > 0 && zone == 2 {
        let Act::Equip(item_uid, target_uid) = cands[proposed].act else { panic!("not equip") };
        let [unit, item] = tok.ptr[proposed];
        assert!(item_uid > 0 && target_uid > 0 && unit > 0 && item > 0);
        assert_eq!(tok.i[unit as usize * TI], TY_UNIT);
        assert_eq!(tok.i[item as usize * TI], TY_ITEM);
        assert_eq!(tok.i[item as usize * TI + 1] as u16, cands[proposed].i);
        let room = (tok.f[9] * 10.).round() as usize;
        let temp = tok.i.chunks_exact(TI).filter(|u| u[0] == TY_UNIT && u[11] == 3).count();
        assert!(room <= 10 && temp == (tok.f[26] * 5.).round() as usize);
        if room < n + temp {
            next = choose(cands, logits, Some((room, temp)));
            assert_ne!(next, proposed);
            risk = Some((room, temp));
        }
    }
    if a == next {
        return (a, logp);
    }
    let final_ns = start.elapsed().as_nanos() as u64;
    if proposed != a {
        let ns = if risk.is_some() { mid.duration_since(start).as_nanos() as u64 } else { final_ns };
        eprintln!("ARK_RETAIN {}", json!({
            "seed":seed,"round":round,"step":step,"count":cands.len(),"expected":a,"alternative":next,
            "original":cands[a].act.json(),"appliedChoice":cands[next].act.json(),
            "uid":uid,"copies":copies,"code":code,"zone":zone,"ns":ns
        }));
    }
    if let Some((room, temp)) = risk {
        let ns = if proposed == a { final_ns } else { final_ns - mid.duration_since(start).as_nanos() as u64 };
        eprintln!("ARK_OVERFLOW {}", json!({
            "seed":seed,"round":round,"step":step,"count":cands.len(),"expected":a,"proposed":proposed,
            "alternative":next,"original":cands[a].act.json(),"proposedChoice":cands[proposed].act.json(),
            "appliedChoice":cands[next].act.json(),"item":cands[proposed].i,"grant":n,"room":room,
            "temp":temp,"code":code,"ns":ns
        }));
    }
    (next, 0.0)
}
