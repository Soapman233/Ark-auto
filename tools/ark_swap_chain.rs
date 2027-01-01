// SPDX-License-Identifier: GPL-3.0-only
// An offline paired replay. Force the same first swap and then stop at the second decision.
use crate::econ::cands::Cand;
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
struct Replay {
    seed: u32,
    first: Move,
    second: Move,
}

static PLAN: OnceLock<Replay> = OnceLock::new();
static DONE: Mutex<usize> = Mutex::new(0);

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32,
    band: Option<&str>,
    round: i64,
    phase: &str,
    step: usize,
    greedy: bool,
    cands: &[Cand],
    a: usize,
    logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let plan = PLAN.get_or_init(|| {
        let s = std::env::var("ARK_SWAP_CHAIN").expect("paired offline replay required");
        serde_json::from_str(&s).expect("invalid swap schedule")
    });
    assert_eq!(plan.seed, seed);
    assert_eq!(plan.first.step + 1, plan.second.step);
    assert!(plan.first.alternative > 0 && plan.second.alternative == 0);
    if step != plan.first.step && step != plan.second.step {
        return (a, logp);
    }
    let mut done = DONE.lock().expect("sequence");
    let index = step - plan.first.step;
    assert_eq!(index, *done);
    let m = [&plan.first, &plan.second][index];
    assert!(greedy && round == 13 && m.round == round && phase == "econ");
    assert_eq!(cands.len(), m.count);
    assert!(cands.iter().all(|c| c.t == 15));
    assert_eq!(a, m.expected);
    let next = m.alternative;
    assert!(next < cands.len() && a != next);
    eprintln!(
        "ARK_CHAIN {}",
        json!({
            "seed":seed, "step":step, "round":round, "count":m.count,
            "expected":a, "alternative":next, "original":cands[a].act.json(),
            "appliedChoice":cands[next].act.json()
        })
    );
    *done += 1;
    (next, 0.0)
}
