// SPDX-License-Identifier: GPL-3.0-only
// Compiled after the original ark_guard_field module in an isolated offline build.
static NEXT: Mutex<Option<(u32, i64, usize, u32)>> = Mutex::new(None);

#[allow(clippy::too_many_arguments)]
pub(super) fn defer(
    seed: u32, band: Option<&str>, round: i64, phase: &str, step: usize, greedy: bool,
    tokens: Option<&Toks>, cands: &[Cand], logits: &[f32], a: usize, logp: f64,
) -> (usize, f64) {
    use crate::econ::cands::{T_EQUIP, T_SELL};
    let prior = pick(seed, band, round, phase, step, greedy, tokens, cands, logits, a, logp);
    if band != Some("band_bonus") {
        return prior;
    }
    let plan = PLAN.get().expect("no deployment plan");
    assert!(plan.deploy);
    let mut pending = NEXT.lock().expect("pending deployment");
    if let Some((s, r, j, uid)) = pending.take() {
        assert!(s == seed && j + 1 == step && prior.0 == a);
        if round != r || cands[a].act != Act::Sell(uid) {
            return prior;
        }
        let start = std::time::Instant::now();
        assert!(greedy && phase == "econ" && cands[a].t == T_SELL && cands[a].a == plan.code);
        assert!(logits.len() == cands.len() && logits.iter().all(|x| x.is_finite()));
        let tok = tokens.expect("no sale tokens");
        let ptr = usize::try_from(tok.ptr[a][0]).expect("missing sale pointer") * TI;
        assert!(ptr > 0 && tok.ptr[a][1] == -1 && tok.i[ptr] == TY_UNIT
            && tok.i[ptr + 1] as u16 == plan.code && tok.i[ptr + 11] == 1);
        assert_eq!(cands.iter().filter(|c| c.act == Act::End).count(), 1);
        let mut best = None;
        for (k, c) in cands.iter().enumerate() {
            if c.t <= T_EQUIP && c.t != T_SELL && best.is_none_or(|i: usize| logits[k] > logits[i]) {
                best = Some(k);
            }
        }
        let next = best.expect("missing legal non-sale");
        let ns = start.elapsed().as_nanos() as u64;
        eprintln!("ARK_DEFER {}", json!({
            "seed":seed,"round":round,"step":step,"count":cands.len(),"uid":uid,"code":plan.code,
            "expected":a,"alternative":next,"original":cands[a].act.json(),
            "appliedChoice":cands[next].act.json(),"ns":ns
        }));
        return (next, 0.0);
    }
    if round == plan.round && (step == plan.step + 1 || step == plan.step + 2)
        && cands[prior.0].a == plan.code {
        if let Act::Field(uid) = cands[prior.0].act {
            assert!(greedy && phase == "econ" && uid > 0);
            *pending = Some((seed, round, step, uid));
        }
    }
    prior
}
