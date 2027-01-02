// SPDX-License-Identifier: GPL-3.0-only
// Isolated offline seat. Predict from the pre-layout inventory, never from
// the original answer, team members, selected partner or a hidden battle.
use serde_json::{json, Value};
use std::io::{self, BufRead};
use std::time::Instant;
use stronghold_rs::{
    coop::cap_clone,
    diy,
    econ::encode::St,
    env::Shared,
    prepfin::{self, Net, Opts, Prep, Tables},
    prepjson,
    teach::{put_plan, GenCfg},
};

#[allow(dead_code)]
mod local {
    include!("ark_scout_direct.rs");
    pub(super) fn proposals(g: &Game) -> Vec<Plan> {
        moves(g)
    }
}

fn evaluate(sh: &'static Shared, gc: &GenCfg, q: &Value) -> Result<Value, String> {
    let st = &q["st"];
    if q.as_object().map(|v| v.len()) != Some(5)
        || st["round"] != 15
        || st["band"] != "band_bonus"
        || st["hidden"] != true
        || st["boss"] != true
        || q["summons"] != true
        || q["trial"] != false
        || q["search"] != false
        || [
            "seed", "rng", "pool", "stats", "diyStock", "pairs", "team", "outcome", "trials",
        ]
        .iter()
        .any(|k| st.get(*k).is_some())
        || st["counters"].get("command:ally").is_some()
    {
        return Err("unexpected seat request".into());
    }
    // Retain both independent reconstruction checks. The first facade
    // verifies deployment cap and bonds. The second exposes the final Game
    // for proposals without fabricating UIDs for newly split summons.
    let native = prepjson::answer(sh, gc, q)?;
    if native["check"]["cap"] != 0
        || native["check"]["bonds"] != json!([])
        || native["swaps"] != json!([])
    {
        return Err("inconsistent roster".into());
    }
    let _guard = diy::ViewGuard::new();
    let mut g = prepjson::game(sh, st)?;
    let net = sh.attn.as_ref().ok_or("no network")?;
    let mut logits = prepfin::forward(net);
    let n = |k: &str| q["us"][k].as_i64().unwrap_or(0);
    let prep = Prep {
        st: St {
            refreshes: n("refreshes"),
            buys: n("buys"),
            sells: n("sells"),
            steps: n("steps"),
        },
        score: None,
    };
    let fin = prepfin::finish(
        &mut g,
        &Tables {
            tabs: &sh.tabs,
            score: &sh.score,
            gains: &sh.gains,
        },
        gc,
        &prep,
        Opts {
            summons: true,
            overflow: false,
            trial: Some(false),
        },
        &mut Net {
            swap: net.has_swap(),
            lay: net.has_lay(),
            logits: &mut logits,
        },
    )?;
    if !fin.swapped.is_empty()
        || prepjson::board(&g) != native["board"]
        || json!(g.econ_links) != native["links"]
    {
        return Err("layout mismatch".into());
    }
    let mut boards = vec![native["board"].clone()];
    for p in local::proposals(&g).into_iter().skip(1) {
        let mut test = cap_clone(&g);
        if !put_plan(&mut test, &p) {
            return Err("unreproducible move".into());
        }
        boards.push(prepjson::board(&test));
    }
    Ok(json!({"boards":boards,"links":native["links"],"check":native["check"]}))
}

fn main() {
    let net = std::env::args().nth(1).unwrap();
    prepfin::setup(&net, "", "", "");
    let sh = Box::leak(Box::new(Shared::load_mode(Some(&net), "mode_multi_abyss")));
    let gc = GenCfg::from_env().unwrap();
    assert!(prepfin::missing(true, true).is_empty());
    for (index, line) in io::stdin().lock().lines().enumerate() {
        let started = Instant::now();
        let row = line.unwrap();
        let result = serde_json::from_str::<Value>(&row)
            .map_err(|_| "json".to_string())
            .and_then(|q| evaluate(sh, &gc, &q))
            .unwrap_or_else(|error| json!({"error":error}));
        println!(
            "{}",
            json!({"index":index,"elapsedUs":started.elapsed().as_micros(),"result":result})
        );
    }
}
