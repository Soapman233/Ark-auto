// SPDX-License-Identifier: GPL-3.0-only
// Apply an ordered prefix of legal sale interventions in a single offline game.
use crate::econ::cands::{Act, Cand};
use serde::Deserialize;
use serde_json::json;
use std::sync::{Mutex, OnceLock};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    step: usize,
    round: i64,
    count: usize,
    expected: usize,
    alternative: usize,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    seed: u32,
    changes: Vec<Change>,
}

static PLAN: OnceLock<Plan> = OnceLock::new();
static CURSOR: Mutex<usize> = Mutex::new(0);

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize,
    greedy: bool, cands: &[Cand], a: usize, logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let plan = PLAN.get_or_init(|| {
        let raw = std::env::var("ARK_SERIES").expect("missing trial");
        let p: Plan = serde_json::from_str(&raw).expect("invalid trial");
        assert!(p.changes.len() <= 2 && p.changes.windows(2).all(|w| {
            w[0].step < w[1].step && w[0].round == w[1].round
        }));
        p
    });
    assert_eq!(seed, plan.seed);
    let mut index = CURSOR.lock().expect("trial cursor");
    let Some(change) = plan.changes.get(*index) else { return (a, logp); };
    if step < change.step {
        return (a, logp);
    }
    assert!(step == change.step && round == change.round && (1..=14).contains(&round));
    assert!(greedy && phase == "econ" && change.count == cands.len() && a == change.expected);
    let next = change.alternative;
    assert!(next != a && next < cands.len() && matches!(cands[a].act, Act::Sell(_)));
    if *index == 0 {
        assert!(matches!(cands[next].act, Act::Sell(_)));
    } else {
        assert!(cands[next].act == Act::End);
    }
    eprintln!("ARK_SERIES {}", json!({
        "seed": seed, "round": round, "step": step, "count": cands.len(),
        "expected": a, "alternative": next, "original": cands[a].act.json(),
        "chosen": cands[next].act.json()
    }));
    *index += 1;
    (next, 0.0)
}
