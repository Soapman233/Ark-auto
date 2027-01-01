// SPDX-License-Identifier: GPL-3.0-only
// Greedy four-seat simulator only. Preserve automatic cleanup and the upstream step cap.
use crate::econ::cands::{Act, Cand, T_EQUIP, T_SELL};
use crate::econ::tokens::{Toks, TI, TY_UNIT};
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
    if step < m.step || (step > m.step && (round > 14 || cands[a].t != T_SELL
        || !p.family.contains(&cands[a].a))) {
        return (a, logp);
    }
    let start = Instant::now();
    assert!(greedy && phase == "econ" && (m.round..=14).contains(&round));
    assert!(logits.len() == cands.len() && logits.iter().all(|v| v.is_finite()));
    assert_eq!(cands.iter().filter(|c| c.act == Act::End).count(), 1, "unique End required");
    let (next, uid, copies, code, zone) = if step == m.step {
        assert!(round == m.round && cands.len() == m.count && a == m.expected);
        assert_eq!(cands[a].act, Act::Refresh);
        assert_eq!(cands[m.alternative].act, Act::Buy(p.slot));
        assert_eq!(cands[m.alternative].a, p.code);
        (m.alternative, 0, 0, p.code, 0)
    } else {
        let Act::Sell(uid) = cands[a].act else { panic!("unit sale required") };
        let tok = tokens.expect("missing sale tokens");
        let ptr = usize::try_from(tok.ptr[a][0]).expect("missing sale source") * TI;
        assert!(uid > 0 && ptr > 0 && tok.ptr[a][1] == -1 && tok.i[ptr] == TY_UNIT);
        let code = cands[a].a;
        let zone = tok.i[ptr + 11];
        assert!(tok.i[ptr + 1] as u16 == code && (1..=3).contains(&zone));
        let copies = tok.i.chunks_exact(TI)
            .filter(|u| u[0] == TY_UNIT && p.family.contains(&(u[1] as u16))).count();
        if copies > 1 {
            return (a, logp);
        }
        assert_eq!(copies, 1, "missing last card");
        let mut best = None;
        for (j, c) in cands.iter().enumerate() {
            if c.t <= T_EQUIP && c.t != T_SELL && best.is_none_or(|k: usize| logits[j] > logits[k]) {
                best = Some(j);
            }
        }
        (best.expect("no legal alternative"), uid, copies, code, zone)
    };
    assert_ne!(a, next);
    let ns = start.elapsed().as_nanos() as u64;
    eprintln!("ARK_RETAIN {}", json!({
        "seed":seed,"round":round,"step":step,"count":cands.len(),"expected":a,"alternative":next,
        "original":cands[a].act.json(),"appliedChoice":cands[next].act.json(),
        "uid":uid,"copies":copies,"code":code,"zone":zone,"ns":ns
    }));
    (next, 0.0)
}
