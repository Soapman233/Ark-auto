// SPDX-License-Identifier: GPL-3.0-or-later
// Ark-Auto's private, one-session adapter for Archettto/alpha-ark v0.4.0.
// The desktop creates price-correct candidates. The upstream engine owns
// attention inference, preparation-end lineup selection and placement.
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    env,
    io::{self, BufRead, Write},
    panic::{catch_unwind, AssertUnwindSafe},
};
use stronghold_rs::{
    econ::{
        attn::AttnWork,
        cands::{Act, Cand, DYN_MAX},
        team::{Team, TM_F, TM_N, TM_UI, TM_UNITS},
        tokens::{TF, TI},
    },
    env::Shared,
    prepfin, prepjson,
    teach::GenCfg,
};

#[derive(Deserialize)]
struct Snapshot {
    u: Vec<i16>,
    f: Vec<f32>,
}

#[derive(Deserialize)]
struct Input {
    ti: Vec<i16>,
    tf: Vec<f32>,
    ptr: Vec<[i16; 2]>,
    tp: Vec<f32>,
    cs: Vec<(u8, u16, u16, u16, u8, Vec<f32>)>,
    tm: Option<Snapshot>,
}

fn step(
    sh: &'static Shared,
    gc: &GenCfg,
    w: &mut AttnWork,
    q: Value,
    coop: bool,
) -> Result<Value, String> {
    if !coop && q.get("tm").is_some() {
        return Err("team input in solo".into());
    }
    if q.get("st").is_some() {
        // Keep search, trial battle and summon deployment disabled in timed play.
        if ["trial", "search", "summons"]
            .iter()
            .any(|key| q[*key] != false)
        {
            return Err("unsupported finish options".into());
        }
        return prepjson::answer(sh, gc, &q);
    }
    let a: Input = serde_json::from_value(q).map_err(|e| e.to_string())?;
    let n = a.ti.len() / TI;
    if !(1..=512).contains(&n)
        || a.ti.len() != n * TI
        || a.tf.len() != n * TF
        || a.tp.len() != n
        || !a.tp.iter().all(|v| (0.0..=1.0).contains(v))
        || a.cs.is_empty()
        || a.cs.len() > 4096
        || a.cs.len() != a.ptr.len()
        || a.ptr.iter().flatten().any(|&p| p < -1 || p >= n as i16)
    {
        return Err("invalid features or candidate pointers".into());
    }
    let mut cands = Vec::with_capacity(a.cs.len());
    for (t, a, b, i, y, dy) in a.cs {
        if t > 12 || t == 11 || dy.len() != DYN_MAX {
            return Err("invalid candidate".into());
        }
        // The forward pass only reads the numeric fields. The controller keeps
        // the corresponding executable actions, in the same order.
        cands.push(Cand {
            t,
            a,
            b,
            i,
            y,
            dy: dy.try_into().unwrap(),
            act: Act::End,
        });
    }
    let team = if let Some(t) = a.tm {
        if t.u.len() != TM_N * TM_UNITS * TM_UI || t.f.len() != TM_N * TM_F {
            return Err("incomplete teammate snapshot".into());
        }
        Some(Team {
            u: t.u,
            f: t.f,
            held: vec![],
        })
    } else {
        None
    };
    let (logits, value) = sh.attn.as_ref().unwrap().forward(
        w,
        &a.ti,
        &a.tf,
        &a.ptr,
        &cands,
        team.as_ref(),
        Some(&a.tp),
        None,
    );
    if !value.is_finite() || !logits.iter().all(|x| x.is_finite()) {
        return Err("non-finite model response".into());
    }
    Ok(json!({"logits":logits,"value":value}))
}

fn main() {
    let coop = match env::args().nth(1).as_deref() {
        Some("coop") => true,
        Some("solo") => false,
        _ => panic!("expected solo or coop"),
    };
    let mode = if coop {
        "mode_multi_abyss"
    } else {
        "mode_single_20"
    };
    let table = if coop { "coop" } else { "solo" };
    let net = "../../models/alpha-ark/econ-v0.4.0";
    let placement = "../../models/alpha-ark/placement-v0.3.0.genrs";
    for (k, v) in [
        ("ECON_MODE", mode),
        ("ECON_VERSION", "act3autochess@V3_1_1"),
        ("SH_DATA_DIR", "version"),
        ("ECON_REAL", "1"),
        ("ECON_DIY", "1"),
        ("ECON_DIY_TIERS", "5"),
        ("ECON_POTENTIAL", "1"),
        ("ECON_DIY_POOL", "data/pool/diy_pool.json"),
        ("ECON_LINEUP14", "1"),
        ("ECON_CULTIVATE", "6=3,*=0"),
        ("ECON_MORPHFEAT", "1"),
        ("ECON_NO_ITEM_SELL", "1"),
        ("SH_DIY", "engine/diy_v3_1_1.json"),
        ("SH_TABLES", "engine/tables_v3_1_1.json"),
        ("SH_SIMDATA", "data/simdata_v3_1_1_diy_p1.json"),
        ("SH_LOADOUT", "data/loadout_v3_1_1.json"),
        (
            "SH_ENEMY_BUFFS",
            if coop {
                "enemy_buffs_multi_abyss.json"
            } else {
                "enemy_buffs_single20.json"
            },
        ),
        ("SH_EQUIP_BAN", "chess_item_5_06:chess_"),
        ("SH_ITEM_ROW", "1"),
        ("SH_NO_AUTOSELL", "1"),
        ("SH_OFFER_LOCK", "1"),
        ("ECON_OFFER_WAIT", "1"),
    ] {
        env::set_var(k, v);
    }
    if coop {
        env::set_var("SH_BOSSRULES", "data/bossrules_mode_multi_abyss.json");
    }
    prepfin::setup(
        net,
        placement,
        placement,
        &format!("../../models/alpha-ark/layer-table-{table}-v0.4.0.json"),
    );
    let sh = Box::leak(Box::new(Shared::load_mode(Some(net), mode)));
    let model = sh.attn.as_ref().expect("attention model");
    let missing = prepfin::missing(model.has_swap(), model.has_lay());
    let gc = GenCfg::from_env().expect("missing generator");
    let ready = missing.is_empty() && model.has_team() && model.has_lay() && model.has_swap();
    println!(
        "{}",
        json!({"ready":ready,"mode":table,"model":"econ-v0.4.0","missing":missing})
    );
    if !ready {
        return;
    }
    let mut work = AttnWork::default();
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines().map_while(Result::ok) {
        let Ok(q) = serde_json::from_str::<Value>(&line) else {
            break;
        };
        let id = q["id"].clone();
        let t = std::time::Instant::now();
        let ans = catch_unwind(AssertUnwindSafe(|| step(sh, &gc, &mut work, q, coop)));
        let response = match ans {
            Ok(Ok(v)) => json!({"id":id,"out":v,"us":t.elapsed().as_micros()}),
            Ok(Err(e)) => json!({"id":id,"error":e}),
            Err(_) => break,
        };
        if writeln!(out, "{response}")
            .and_then(|_| out.flush())
            .is_err()
        {
            break;
        }
    }
}
