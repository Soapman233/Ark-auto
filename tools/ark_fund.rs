// SPDX-License-Identifier: GPL-3.0-only
// A bounded sequence of existing legal actions in the offline simulator.
// No sale is addressed by a forecast UID. Re-evaluate the visible hand each time.
use crate::econ::cands::{Act, Cand};
use crate::econ::tokens::{Toks, TF, TI, TY_SHOP, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::sync::OnceLock;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Fund {
    seed: u32,
    round: i64,
    step: usize,
    slot: usize,
    code: u16,
    price: usize,
    gap: usize,
    cores: [u16; 8],
}

static PLAN: OnceLock<Fund> = OnceLock::new();

fn amount(x: f32, scale: f32) -> usize {
    let v = x * scale;
    assert!(v.is_finite() && v >= 0. && (v - v.round()).abs() < 0.01);
    v.round() as usize
}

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
    let p = PLAN.get_or_init(|| {
        serde_json::from_str(&std::env::var("ARK_FUND").expect("missing funding plan"))
            .expect("invalid funding plan")
    });
    assert_eq!(p.seed, seed);
    if step < p.step || step > p.step + p.gap + 1 {
        return (a, logp);
    }
    assert!(greedy && phase == "econ" && round == p.round && logits.len() == cands.len());
    let t = tokens.expect("missing observation");
    let i = step - p.step;
    let funds = amount(t.f[1], 20.);
    assert!((1..=3).contains(&p.gap) && t.f[17] == 0. && t.f[26] == 0.);
    assert!(amount(t.f[9], 10.) > 0 && amount(t.f[3], 6.) == if i == 0 { 4 } else { 5 });
    let pos =
        t.i.chunks_exact(TI)
            .position(|u| u[0] == TY_SHOP && u[5] as usize == p.slot + 1)
            .expect("missing shelf");
    let offer = &t.f[pos * TF..(pos + 1) * TF];
    assert!(
        t.i[pos * TI + 1] as u16 == p.code
            && amount(offer[2], 5.) == p.price
            && offer[10] == 1.
            && offer[5] == 0.
            && offer[8] == 0.
            && offer[0] == 1.
    );
    let mut best = None;
    let mut options = 0;
    let mut singleton = false;
    for (j, c) in cands.iter().enumerate() {
        if !matches!(c.act, Act::Sell(_)) || c.a == p.code || p.cores.contains(&c.a) {
            continue;
        }
        let k = usize::try_from(t.ptr[j][0]).expect("missing unit");
        let unit = &t.i[k * TI..(k + 1) * TI];
        let u = &t.f[k * TF..(k + 1) * TF];
        assert!(unit[0] == TY_UNIT && unit[1] as u16 == c.a && t.ptr[j][1] == -1);
        if unit[11] != 2
            || unit[2..5] != [0; 3]
            || amount(u[8], 6.) != 1
            || [0, 4, 5, 10, 17, 18].iter().any(|&n| u[n] != 0.)
        {
            continue;
        }
        options += 1;
        let single = u[2] == 0.5;
        if best.is_none_or(|k: usize| {
            (single && !singleton) || (single == singleton && logits[j] > logits[k])
        }) {
            best = Some(j);
            singleton = single;
        }
    }
    let next = if i == 0 {
        assert!(funds + p.gap == amount(t.f[4], 15.) + p.price && options >= p.gap);
        cands
            .iter()
            .position(|c| c.act == Act::Level)
            .expect("no upgrade")
    } else {
        assert_eq!(funds + p.gap, p.price + i - 1);
        if i <= p.gap {
            assert!(options >= p.gap - i + 1);
            best.expect("no safe hand sale")
        } else {
            cands
                .iter()
                .position(|c| c.act == Act::Buy(p.slot) && c.a == p.code)
                .expect("no merge")
        }
    };
    eprintln!(
        "ARK_FUND {}",
        json!({
            "seed":seed, "round":round, "step":step, "count":cands.len(), "options":options,
            "expected":a, "selected":next, "act":cands[next].act.json(), "gold":funds
        })
    );
    if next == a {
        (a, logp)
    } else {
        (next, 0.)
    }
}
