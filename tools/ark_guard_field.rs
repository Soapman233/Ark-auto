// SPDX-License-Identifier: GPL-3.0-only
// Offline only. Buy the selected operator, optionally field it in the next
// economic step. When full, only bench a lower-tier unequipped non-core.
use crate::econ::cands::{Act, Cand};
use crate::econ::tokens::{Toks, TF, TI, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::{Mutex, OnceLock};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    seed: u32,
    round: i64,
    step: usize,
    code: u16,
    tier: i32,
    slot: usize,
    families: [[u16; 2]; 4],
    deploy: bool,
}

static PLAN: OnceLock<Plan> = OnceLock::new();
static BENCHED: Mutex<bool> = Mutex::new(false);

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32,
    band: Option<&str>,
    round: i64,
    phase: &str,
    step: usize,
    greedy: bool,
    tokens: Option<&Toks>,
    cands: &[Cand],
    logits: &[f32],
    a: usize,
    logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let plan = PLAN.get_or_init(|| {
        let raw = std::env::var("ARK_GUARD_FIELD").expect("missing field experiment");
        serde_json::from_str(&raw).expect("unexpected field plan")
    });
    assert_eq!(plan.seed, seed);
    if step == plan.step {
        let (next, lp) =
            super::ark_branch::pick(seed, band, round, phase, step, greedy, cands, a, logp);
        assert_eq!(round, plan.round);
        assert_eq!(cands[next].act, Act::Buy(plan.slot));
        assert_eq!(cands[next].a, plan.code);
        return (next, lp);
    }
    if !plan.deploy || step < plan.step || step > plan.step + 2 {
        return (a, logp);
    }
    let mut benched = BENCHED.lock().expect("bench status");
    if step == plan.step + 2 && !*benched {
        return (a, logp);
    }
    assert!(phase == "econ" && greedy && round == plan.round && cands.len() == logits.len());
    let tok = tokens.expect("missing unit state");
    let count = tok
        .i
        .chunks_exact(TI)
        .filter(|u| u[0] == TY_UNIT && u[1] as u16 == plan.code)
        .count();
    assert_eq!(count, 1);
    let mut field = None;
    let mut bench = None;
    for (j, c) in cands.iter().enumerate() {
        let on = matches!(c.act, Act::Field(_)) && c.a == plan.code;
        if !on && !matches!(c.act, Act::Bench(_)) {
            continue;
        }
        let p = usize::try_from(tok.ptr[j][0]).expect("invalid pointer");
        let u = &tok.i[p * TI..(p + 1) * TI];
        let f = &tok.f[p * TF..(p + 1) * TF];
        assert!(p > 0 && tok.ptr[j][1] == -1 && u[0] == TY_UNIT && u[1] as u16 == c.a);
        if on {
            assert!(field.is_none() && u[11] == 2);
            field = Some(j);
        } else if u[11] == 1
            && f[0] == 0.0
            && f[5] == 0.0
            && f[10] == 0.0
            && f[17] == 0.0
            && f[18] == 0.0
            && f[4] == 0.0
            && ((f[1] * 6.0).round() as i32) < plan.tier
            && !plan.families.iter().flatten().any(|v| *v == c.a)
            && bench.is_none_or(|k: usize| logits[j] > logits[k])
        {
            bench = Some(j);
        }
    }
    if *benched {
        assert!(field.is_some(), "no deployment after bench");
    }
    let Some(next) = field.or(bench) else {
        return (a, logp);
    };
    *benched = field.is_none();
    eprintln!(
        "ARK_DEPLOY {}",
        json!({"seed":seed,"round":round,"step":step,"count":cands.len(),
        "expected":a,"alternative":next,"appliedChoice":cands[next].act.json(),"code":cands[next].a})
    );
    if next == a {
        (a, logp)
    } else {
        (next, 0.0)
    }
}
