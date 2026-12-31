// SPDX-License-Identifier: GPL-3.0-only
// Local simulation adapter. Never creates, removes or executes an action.
use crate::econ::cands::{Cand, MISC, T_BUY, T_SELL, T_BENCH, T_FIELD, T_SWAP};
use crate::econ::tokens::{Toks, TI, TY_UNIT};
use serde::Deserialize;
use std::{collections::BTreeMap, sync::OnceLock};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    // Canonical ID for both the normal and upgraded copies of each target.
    ids: BTreeMap<u16, u16>,
    theta: [f32; 5],
}

impl Profile {
    fn target(&self, id: u16) -> u16 {
        self.ids.get(&id).copied().unwrap_or(0)
    }
}

pub(super) fn adjust(band: Option<&str>, round: i64, tok: Option<&Toks>,
                     cands: &[Cand], logits: &mut [f32]) {
    static PROFILES: OnceLock<BTreeMap<String, Profile>> = OnceLock::new();
    let profiles = PROFILES.get_or_init(|| match std::env::var("ECON_ARK_EXPLORATION") {
        Ok(s) => serde_json::from_str(&s).expect("invalid exploration settings"),
        Err(_) => BTreeMap::new(),
    });
    let Some(p) = band.and_then(|b| profiles.get(b)) else { return };
    let t = tok.expect("missing state tokens");
    if !(2..=13).contains(&round) || cands.len() <= 1 || t.f[2]*40.0 < 5.0
        || t.f[26] > 0.0 || t.f[17] > 0.0 || t.f[15]*40.0 >= 32.0
        || !cands.iter().any(|c| matches!(c.t,T_BUY|T_FIELD|T_BENCH|T_SELL|T_SWAP)) { return; }
    let mut owned = Vec::new();
    let mut fielded = Vec::new();
    for u in t.i.chunks_exact(TI).filter(|u| u[0] == TY_UNIT) {
        let id = p.target(u[1] as u16);
        if id == 0 { continue; }
        owned.push(id);
        if u[11] == 1 { fielded.push(id); }
    }
    let room = (t.f[9] * 10.0).round() >= 2.0;
    let budget = (t.f[1] * 20.0).round();
    let buy = room && budget >= 2.0 && owned.len() <= fielded.len() + 1
        && (t.f[8] * 3.0).round() <= 1.0;
    let at = |pos:i16, area:i16| -> Option<u16> {
        if pos < 0 { return None; }
        let start = pos as usize * TI;
        let u = t.i.get(start..start+TI)?;
        if u[0] == TY_UNIT && u[11] == area { Some(p.target(u[1] as u16)) } else { None }
    };
    let mut counts = [0usize; 5];
    let mut high = [f32::NEG_INFINITY; 5];
    let best = logits.iter().copied().fold(f32::NEG_INFINITY, f32::max);
    let mut labels = vec![5usize; cands.len()];
    for (i, c) in cands.iter().enumerate() {
        let id = p.target(c.a);
        let key = match c.t {
            T_BUY if buy && id != 0 && c.i == 0 && !owned.contains(&id)
                && (c.dy[MISC+1] * budget).round() <= budget - 1.0 =>
                if round <= 6 {0} else {1},
            T_FIELD if id != 0 && !fielded.contains(&id) => 2,
            T_SELL | T_BENCH if room && id != 0 && owned.iter().filter(|k| **k == id).count() == 1 => 3,
            T_SWAP => {
                let [enter, leave] = t.ptr[i];
                let a = at(enter, 2).unwrap_or(0);
                if a == 0 || fielded.contains(&a) || at(leave, 1) != Some(0) { continue; }
                4
            }
            _ => continue,
        };
        labels[i] = key;
        counts[key] += 1;
        high[key] = high[key].max(logits[i]);
    }
    let mut shifts = [0.0f32; 5];
    for k in 0..5 {
        if counts[k] == 0 { continue; }
        let weight = p.theta[k];
        assert!(weight.is_finite() && (-9.0..=3.0).contains(&weight));
        shifts[k] = if k == 3 { weight.min(0.0) }
                    else { (best + weight - (counts[k] as f32).ln() - high[k]).max(0.0) };
    }
    for (logit,k) in logits.iter_mut().zip(labels) {
        if k < 5 { *logit += shifts[k]; }
    }
}
