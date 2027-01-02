// SPDX-License-Identifier: GPL-3.0-only
// Offline only. Included after the pinned R10 purchase adapter.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Second {
    expected: usize,
    alternative: usize,
    count: usize,
    code: u16,
    slot: usize,
    action: String,
}

#[allow(clippy::too_many_arguments)]
pub(super) fn pair(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize, greedy: bool,
    tokens: Option<&Toks>, cands: &[Cand], logits: &[f32], a: usize, logp: f64,
) -> (usize, f64) {
    let prior = pick(seed, band, round, phase, step, greedy, tokens, cands, logits, a, logp);
    if band != Some("band_bonus") {
        return prior;
    }
    let plan = PLAN.get().expect("missing purchase plan");
    assert!(!plan.deploy && plan.round == 10);
    if step != plan.step + 1 {
        return prior;
    }
    let s: Second = serde_json::from_str(&std::env::var("ARK_SECOND").expect("missing second action"))
        .expect("invalid second action");
    assert!(greedy && phase == "econ" && round == plan.round && prior.0 == a);
    assert!(a == s.expected && cands.len() == s.count && s.slot != plan.slot && s.code != plan.code);
    assert!(cands[a].act == Act::Buy(s.slot) && cands[a].a == s.code);
    let action = match s.action.as_str() {
        "end" => Act::End,
        "refresh" => Act::Refresh,
        _ => panic!("unregistered action"),
    };
    assert!(cands[s.alternative].act == action && cands.iter().filter(|c| c.act == action).count() == 1);
    eprintln!("ARK_SECOND {}", json!({
        "seed":seed,"round":round,"step":step,"count":cands.len(),
        "expected":a,"alternative":s.alternative,"original":cands[a].act.json(),
        "appliedChoice":action.json(),"code":s.code
    }));
    (s.alternative, 0.0)
}
