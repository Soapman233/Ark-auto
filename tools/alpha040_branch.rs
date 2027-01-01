// SPDX-License-Identifier: GPL-3.0-only
// Offline counterfactuals only. Choose an existing economics candidate once,
// after ranking and before the simulator applies it. Never modify the model.
use crate::econ::cands::Cand;
use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Choice {
    step: usize,
    round: i64,
    count: usize,
    expected: usize,
    alternative: usize,
}

static PLAN: OnceLock<BTreeMap<u32, Choice>> = OnceLock::new();
static SEEN: Mutex<Vec<u32>> = Mutex::new(Vec::new());

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize,
                   greedy: bool, cands: &[Cand], a: usize, logp: f64) -> (usize, f64) {
    if band != Some("band_bonus") { return (a, logp); }
    let plan = PLAN.get_or_init(|| {
        let raw = std::env::var("ARK_OFFLINE_BRANCH").expect("branch plan required");
        serde_json::from_str(&raw).expect("invalid branch plan")
    });
    let Some(c) = plan.get(&seed) else { return (a, logp) };
    if c.step != step { return (a, logp); }
    assert!(greedy && phase == "econ" && round == c.round && cands.len() == c.count);
    assert!(a == c.expected && c.alternative < cands.len() && a != c.alternative);
    let mut seen = SEEN.lock().expect("branch lock");
    assert!(!seen.contains(&seed), "duplicate intervention");
    seen.push(seed);
    let next = c.alternative;
    eprintln!("ARK_BRANCH {}", json!({
        "seed": seed, "band": band, "round": round, "step": step, "count": cands.len(),
        "expected": a, "alternative": next, "original": cands[a].act.json(),
        "appliedChoice": cands[next].act.json()
    }));
    // Conditional probability 1 under the intervention, not a policy sample.
    (next, 0.0)
}
