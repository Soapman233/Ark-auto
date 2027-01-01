// SPDX-License-Identifier: GPL-3.0-only
// Offline diagnostics only. No inputs, override actions or relabeling of team data.
use super::*;
use stronghold_rs::econ::{attn::forward_toks, encode::St, tokens::Toks};
use stronghold_rs::prepfin::{Net, Opts, Prep, Tables};

pub(super) fn capture(
    sh: &'static Shared,
    gc: &GenCfg,
    q: &Value,
    coop: bool,
) -> Result<Value, String> {
    let st = &q["st"];
    if !coop
        || q.get("tm").is_some()
        || st["round"] != 13
        || st["band"] != "band_bonus"
        || q["overflow"] == true
        || q.get("sc").is_some()
    {
        return Err("requires one desktop R13 preparation, no team, score or overflow".into());
    }
    // Only the diagnostic forward pass sees the archived teammate snapshot.
    let compare = if let Some(snapshot) = q.get("offlineTeam") {
        let t: Snapshot = serde_json::from_value(snapshot.clone()).map_err(|e| e.to_string())?;
        if t.u.len() != TM_N * TM_UNITS * TM_UI
            || t.f.len() != TM_N * TM_F
            || !t.f.iter().all(|v| v.is_finite())
        {
            return Err("invalid offline comparison".into());
        }
        Some(Team {
            u: t.u,
            f: t.f,
            held: vec![],
        })
    } else {
        None
    };
    let original = prepjson::answer(sh, gc, q)?;
    let _view = stronghold_rs::diy::ViewGuard::new();
    stronghold_rs::econ::team::set(None);
    let mut g = prepjson::game(sh, st)?;
    let net = sh.attn.as_ref().ok_or("no attention")?;
    let mut work = AttnWork::default();
    let mut record = Value::Null;
    let mut logits = |tokens: &Toks, candidates: &[Cand]| {
        let (scores, value) = forward_toks(net, &mut work, tokens, candidates);
        if record.is_null() && candidates.iter().all(|a| a.t == 15) {
            let choices: Vec<Value> = candidates
                .iter()
                .map(|a| serde_json::from_str(&a.act.json()).unwrap())
                .collect();
            record = json!({"ti":tokens.i,"tf":tokens.f,"cp":tokens.ptr,"ly":tokens.ly,"value":value,
                          "logits":scores,"options":choices,"team":tokens.tm.is_some()});
            if let Some(team) = compare.as_ref() {
                let mut separate = AttnWork::default();
                let (other, critic) = net.forward(
                    &mut separate,
                    &tokens.i,
                    &tokens.f,
                    &tokens.ptr,
                    candidates,
                    Some(team),
                    Some(&tokens.p),
                    Some(&tokens.ly),
                );
                record["counterfactual"] = json!({"logits":other,"value":critic});
            }
        }
        scores
    };
    let count = |name: &str| q["us"][name].as_i64().unwrap_or(0);
    let prep = Prep {
        st: St {
            refreshes: count("refreshes"),
            buys: count("buys"),
            sells: count("sells"),
            steps: count("steps"),
        },
        score: None,
    };
    let result = prepfin::finish(
        &mut g,
        &Tables {
            tabs: &sh.tabs,
            score: &sh.score,
            gains: &sh.gains,
        },
        gc,
        &prep,
        Opts {
            summons: false,
            overflow: false,
            trial: Some(false),
        },
        &mut Net {
            swap: net.has_swap(),
            lay: net.has_lay(),
            logits: &mut logits,
        },
    )?;
    if original["swaps"] != json!(result.swapped)
        || original["board"] != prepjson::board(&g)
        || original["links"] != json!(g.econ_links)
    {
        return Err("probe changed native preparation".into());
    }
    Ok(json!({"native":original,"first":record}))
}
