// SPDX-License-Identifier: GPL-3.0-only
// One named action per simulated game. The sale must already be greedy.
use crate::econ::cands::{Act, Cand};
use crate::econ::tokens::{Toks, TF, TI, TY_SHOP, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::OnceLock;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    seed: u32,
    step: usize,
    round: i64,
    uid: u32,
    code: u16,
    expected: usize,
    target: Target,
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Target {
    Field { index: usize },
    Buy { slot: usize, id: u16, price: i32 },
}

static SPEC: OnceLock<Spec> = OnceLock::new();

#[allow(clippy::too_many_arguments)]
pub(super) fn pick(
    seed: u32,
    band: Option<&str>,
    round: i64,
    phase: &str,
    step: usize,
    greedy: bool,
    temp_empty: bool,
    tokens: Option<&Toks>,
    cands: &[Cand],
    a: usize,
    logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") {
        return (a, logp);
    }
    let s = SPEC.get_or_init(|| {
        serde_json::from_str(&std::env::var("ARK_TRADE").expect("target")).expect("invalid target")
    });
    assert!(s.seed == seed && greedy);
    if step != s.step && step != s.step + 1 {
        return (a, logp);
    }
    let initial = step == s.step;
    if !initial && matches!(s.target, Target::Field { .. }) {
        return (a, logp);
    }
    assert!(phase == "econ" && s.round == round && temp_empty);
    let t = tokens.expect("missing tokens");
    let ptr = |j: usize| usize::try_from(t.ptr[j][0]).expect("missing source");
    if initial {
        assert!(a == s.expected && cands[a].act == Act::Sell(s.uid) && cands[a].a == s.code);
        assert!(t.i[ptr(a) * TI] == TY_UNIT && t.i[ptr(a) * TI + 1] as u16 == s.code);
    }
    let next = match s.target {
        Target::Field { index } => {
            assert!(
                cands[index].act == Act::Field(s.uid)
                    && cands[index].a == s.code
                    && ptr(index) == ptr(a)
            );
            index
        }
        Target::Buy { slot, id, price } => {
            let mut hits =
                t.i.chunks_exact(TI)
                    .enumerate()
                    .filter(|(_, i)| i[0] == TY_SHOP && i[5] == slot as i16 + 1);
            let (p, unit) = hits.next().expect("missing shop slot");
            let f = &t.f[p * TF..(p + 1) * TF];
            assert!(
                hits.next().is_none()
                    && unit[1] as u16 == id
                    && f[0] == 1.0
                    && f[5] == 0.0
                    && f[15] == 0.0
                    && (f[2] * 5.0).round() as i32 == price
            );
            let mut choices = cands
                .iter()
                .enumerate()
                .filter(|(_, c)| c.act == Act::Buy(slot));
            if initial {
                assert!(choices.next().is_none());
                a
            } else {
                let (j, c) = choices.next().expect("purchase did not unlock");
                assert!(choices.next().is_none() && c.a == id && ptr(j) == p);
                j
            }
        }
    };
    eprintln!(
        "ARK_TRADE {}",
        json!({"seed":seed,"step":step,"round":round,
        "original":a,"applied":next,"action":cands[next].act.json()})
    );
    if next == a {
        (a, logp)
    } else {
        (next, 0.0)
    }
}
