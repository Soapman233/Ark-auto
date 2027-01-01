// SPDX-License-Identifier: GPL-3.0-only
// Isolated four-seat trial. The optional first buy uses the original branch adapter.
use crate::econ::cands::{Act, Cand, T_EQUIP, T_SELL};
use crate::econ::tokens::{Toks, TI, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::OnceLock;
use std::time::Instant;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Purchase {
    code: u16,
    slot: usize,
    index: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    seed: u32,
    step: usize,
    round: i64,
    expected: usize,
    count: usize,
    buy: Option<Purchase>,
    families: [[u16; 2]; 4],
}

static PLAN: OnceLock<Plan> = OnceLock::new();

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize, greedy: bool,
    tokens: Option<&Toks>, cands: &[Cand], logits: &[f32], a: usize, logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let plan = PLAN.get_or_init(|| {
        let raw = std::env::var("ARK_SHIELD").expect("missing offline shield plan");
        let p: Plan = serde_json::from_str(&raw).expect("invalid shield plan");
        assert!((8..=13).contains(&p.round));
        let mut codes = std::collections::BTreeSet::new();
        assert!(p.families.iter().flatten().all(|id| *id != 0 && codes.insert(*id)));
        p
    });
    assert_eq!(plan.seed, seed);
    if step == plan.step {
        assert!(greedy && phase == "econ" && round == plan.round && cands.len() == plan.count);
        assert!(a == plan.expected && cands[a].act == Act::Refresh);
        if let Some(buy) = &plan.buy {
            let (next, lp) = super::ark_branch::pick(seed, band, round, phase, step, greedy, cands, a, logp);
            assert_eq!(next, buy.index);
            assert_eq!(cands[next].act, Act::Buy(buy.slot));
            assert_eq!(cands[next].a, buy.code);
            assert!(buy.code > 0 && lp == 0.0);
            return (next, lp);
        }
        return (a, logp);
    }
    if step < plan.step || round > 14 || cands[a].t != T_SELL {
        return (a, logp);
    }
    let code = cands[a].a;
    let Some(family) = plan.families.iter().find(|pair| pair.contains(&code)) else {
        return (a, logp);
    };
    let start = Instant::now();
    let Act::Sell(uid) = cands[a].act else { panic!("unit sale required") };
    let tok = tokens.expect("missing economic observation");
    let ptr = usize::try_from(tok.ptr[a][0]).expect("missing source") * TI;
    assert!(greedy && phase == "econ" && round >= plan.round && uid > 0);
    assert!(ptr > 0 && tok.ptr[a][1] == -1 && tok.i[ptr] == TY_UNIT && tok.i[ptr + 1] as u16 == code);
    let zone = tok.i[ptr + 11];
    assert!((1..=3).contains(&zone));
    let copies = tok.i.chunks_exact(TI)
        .filter(|u| u[0] == TY_UNIT && family.contains(&(u[1] as u16))).count();
    assert!(copies > 0);
    if copies > 1 || zone == 3 {
        return (a, logp);
    }
    assert!(logits.len() == cands.len() && logits.iter().all(|v| v.is_finite()));
    assert_eq!(cands.iter().filter(|c| c.act == Act::End).count(), 1, "unique End required");
    let mut best = None;
    for (j, c) in cands.iter().enumerate() {
        if c.t <= T_EQUIP && c.t != T_SELL && best.is_none_or(|k: usize| logits[j] > logits[k]) {
            best = Some(j);
        }
    }
    let next = best.expect("no legal economic fallback");
    let ns = start.elapsed().as_nanos() as u64;
    eprintln!("ARK_SHIELD {}", json!({
        "seed":seed,"round":round,"step":step,"count":cands.len(),
        "expected":a,"alternative":next,"original":cands[a].act.json(),
        "appliedChoice":cands[next].act.json(),"uid":uid,"copies":copies,
        "code":code,"zone":zone,"ns":ns
    }));
    (next, 0.0)
}
