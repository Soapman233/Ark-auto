// SPDX-License-Identifier: GPL-3.0-only
// Local greedy simulation only. Emit raw sale proposals even when left intact.
use crate::econ::cands::{Act, Cand, T_EQUIP, T_SELL};
use crate::econ::tokens::{Toks, TI, TY_UNIT};
use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};

#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
enum Mode {
    Observe,
    Once,
    Hold,
    Pivot,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    mode: Mode,
    ids: BTreeMap<u16, u8>,
}

#[derive(Default)]
struct Focus {
    core: u8,
    uid: u32,
    unlocked: bool,
}

static SPEC: OnceLock<Spec> = OnceLock::new();
static SEATS: Mutex<BTreeMap<u32, Focus>> = Mutex::new(BTreeMap::new());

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
    logits: &[f32],
    a: usize,
    logp: f64,
) -> (usize, f64) {
    if band != Some("band_bonus") || phase != "econ" || cands[a].t != T_SELL {
        return (a, logp);
    }
    let spec = SPEC.get_or_init(|| {
        let raw = std::env::var("ARK_HOLD_PLAN").expect("missing hold plan");
        serde_json::from_str(&raw).expect("invalid hold plan")
    });
    let Some(&id) = spec.ids.get(&cands[a].a) else {
        return (a, logp);
    };
    let Act::Sell(uid) = cands[a].act else {
        panic!("invalid sale")
    };
    let tok = tokens.expect("missing tokens");
    assert!(greedy && id > 0 && uid > 0 && logits.len() == cands.len());
    let ptr = usize::try_from(tok.ptr[a][0]).expect("missing sale source") * TI;
    assert!(tok.i[ptr] == TY_UNIT && tok.i[ptr + 1] as u16 == cands[a].a);
    let mut copies = 0;
    let mut partner = false;
    for unit in tok.i.chunks_exact(TI).filter(|u| u[0] == TY_UNIT) {
        if let Some(&other) = spec.ids.get(&(unit[1] as u16)) {
            if other == id {
                copies += 1;
            } else {
                partner = true;
            }
        }
    }
    assert!(copies > 0);
    let mut best = None;
    for (j, c) in cands.iter().enumerate() {
        if c.t <= T_EQUIP && c.t != T_SELL && best.is_none_or(|k: usize| logits[j] > logits[k]) {
            best = Some(j);
        }
    }
    let mut sessions = SEATS.lock().expect("hold lock");
    let state = sessions.entry(seed).or_default();
    let eligible = (1..=14).contains(&round) && copies == 1 && best.is_some();
    let first = eligible && state.core == 0;
    if first {
        state.core = id;
        state.uid = uid;
    }
    let reason = if !eligible {
        "outside"
    } else if id != state.core {
        "other"
    } else if spec.mode == Mode::Observe {
        "observe"
    } else if spec.mode == Mode::Once && !first {
        "spent"
    } else if spec.mode != Mode::Pivot {
        "protect"
    } else if state.unlocked {
        "released"
    } else if tok.f[17] > 0.0 {
        "pending"
    } else if !temp_empty {
        "overflow"
    } else if tok.f[9] < 0.05 {
        "full"
    } else if tok.f[2] * 40.0 < 4.5 {
        "lowLife"
    } else if round >= 10 && !partner {
        "noPartner"
    } else {
        "protect"
    };
    if matches!(
        reason,
        "pending" | "overflow" | "full" | "lowLife" | "noPartner"
    ) {
        state.unlocked = true;
    }
    let next = if reason == "protect" {
        best.unwrap()
    } else {
        a
    };
    eprintln!(
        "ARK_HOLD {}",
        json!({
            "seed":seed,"round":round,"step":step,"expected":a,"alternative":best,"applied":next,
            "id":id,"uid":uid,"focus":state.core,"firstUid":state.uid,"copies":copies,
            "partner":partner,"first":first,"reason":reason,"chosen":cands[next].act.json()
        })
    );
    if next == a {
        (a, logp)
    } else {
        (next, 0.0)
    }
}
