// SPDX-License-Identifier: GPL-3.0-only
// Offline paired replay. Only the two selected decisions of seat zero may change.
use crate::econ::cands::{Act, Cand, T_EQUIP, T_SELL};
use crate::econ::tokens::{Toks, TI, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::{Mutex, OnceLock};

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
    second: Move,
    code: u16,
    family: [u16; 2],
    slot: usize,
    sale_code: u16,
    zone: i16,
}

static PLAN: OnceLock<Plan> = OnceLock::new();
static DONE: Mutex<usize> = Mutex::new(0);

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize, greedy: bool,
    tokens: Option<&Toks>, cands: &[Cand], logits: &[f32], a: usize, logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let p = PLAN.get_or_init(|| {
        let text = std::env::var("ARK_BUY_KEEP").expect("offline replay required");
        serde_json::from_str(&text).expect("invalid buy and keep plan")
    });
    assert_eq!(p.seed, seed);
    assert!(p.first.step < p.second.step && p.family.contains(&p.code));
    if step < p.first.step || step > p.second.step {
        return (a, logp);
    }
    assert!(greedy && round == 12 && logits.len() == cands.len());
    let mut uid = 0;
    let mut copies = 0;
    if step > p.first.step && cands[a].t == T_SELL && p.family.contains(&cands[a].a) {
        let Act::Sell(id) = cands[a].act else { panic!("unit sale required") };
        uid = id;
        let tok = tokens.expect("missing sale tokens");
        let ptr = usize::try_from(tok.ptr[a][0]).expect("missing sale source") * TI;
        assert!(uid > 0 && ptr > 0 && tok.ptr[a][1] == -1 && tok.i[ptr] == TY_UNIT);
        assert_eq!(tok.i[ptr + 1] as u16, cands[a].a);
        copies = tok.i.chunks_exact(TI)
            .filter(|u| u[0] == TY_UNIT && p.family.contains(&(u[1] as u16))).count();
        if step < p.second.step {
            assert!(copies > 1, "earlier last copy sale");
        } else {
            assert_eq!(tok.i[ptr + 11], p.zone);
        }
    }
    if step != p.first.step && step != p.second.step {
        return (a, logp);
    }
    let mut done = DONE.lock().expect("sequence");
    let index = usize::from(step == p.second.step);
    assert_eq!(*done, index);
    let m = [&p.first, &p.second][index];
    assert!(phase == "econ" && round == m.round && m.count == cands.len());
    assert!(logits.iter().all(|v| v.is_finite()));
    assert_eq!(a, m.expected);
    let next = m.alternative;
    assert!(next < cands.len() && next != a);
    if index == 0 {
        assert_eq!(cands[a].act, Act::Refresh);
        assert_eq!(cands[next].act, Act::Buy(p.slot));
        assert_eq!(cands[next].a, p.code);
    } else {
        assert!(uid > 0 && copies == 1 && cands[a].a == p.sale_code);
        assert!(cands.iter().any(|c| c.act == Act::End));
        let mut best = None;
        for (j, c) in cands.iter().enumerate() {
            if c.t <= T_EQUIP && c.t != T_SELL && best.is_none_or(|k: usize| logits[j] > logits[k]) {
                best = Some(j);
            }
        }
        assert_eq!(best, Some(next));
    }
    eprintln!("ARK_KEEP {}", json!({
        "seed":seed,"round":round,"step":step,"count":m.count,"expected":a,"alternative":next,
        "original":cands[a].act.json(),"appliedChoice":cands[next].act.json(),
        "uid":uid,"copies":copies
    }));
    *done += 1;
    (next, 0.0)
}
