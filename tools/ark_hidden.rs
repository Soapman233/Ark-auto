// SPDX-License-Identifier: GPL-3.0-only
// Offline only. No model has access to these labels while acting.
use super::*;

pub(super) fn alternatives<'d>(g: &Game<'d>, seat: usize) -> Vec<Game<'d>> {
    if seat != 0
        || Some(g.round) != g.d.hidden_round()
        || g.band_id.as_deref() != Some("band_bonus")
    {
        return vec![];
    }
    assert!(
        leader::cfg().is_none() && crate::search::cfg().is_none() && crate::trial::cfg().is_none()
    );
    assert!(crate::laychoice::place_on());
    let Some(b) = crate::laychoice::candidates(&cap_clone(g), crate::laychoice::cfg().unwrap())
    else {
        return vec![];
    };
    if b.lcs.len() < 2 {
        return vec![];
    }
    // Do not fork an automatic sale. Its pool release can affect other seats.
    if !no_autosell() && g.hand.iter().all(Option::is_some) {
        eprintln!("ARK_HIDDEN_SKIP hand");
        return vec![];
    }
    b.lcs
        .into_iter()
        .enumerate()
        .map(|(k, l)| {
            let mut alt = if k == 0 {
                cap_clone(g)
            } else {
                cap_clone(&l.g)
            };
            crate::laychoice::place(&mut alt, k != 0);
            alt
        })
        .collect()
}

#[allow(clippy::too_many_arguments)]
pub(super) fn replay<'d>(
    live: &Coop<'d>,
    choices: Vec<Game<'d>>,
    rec: Option<&Value>,
    sim: &SimCtx,
    pairs: &[Vec<usize>],
    seed: u32,
    team_lp: f64,
    lp_at_final: &[f64; SEATS],
) {
    if choices.is_empty() {
        return;
    }
    let rec = rec.unwrap();
    let chosen = rec["a"].as_u64().unwrap() as usize;
    assert_eq!(rec["n"].as_u64().unwrap() as usize, choices.len());
    assert_eq!(
        crate::prepjson::board(&choices[chosen]),
        crate::prepjson::board(&live.seats[0])
    );
    let alive = live.alive();
    let tls = crate::diy::take_view();
    let mut rows = vec![];
    for (k, mut alt) in choices.into_iter().enumerate() {
        crate::diy::put_view(tls.clone());
        let board = crate::prepjson::board(&alt);
        let mut c = Coop {
            seats: live.seats.iter().map(cap_clone).collect(),
            holder: live.holder,
            views: live.views.clone(),
            view_at: live.view_at,
        };
        // The shared shop and RNGs reside with the last seat that finished.
        // The local match copy always inherits seat zero's *current* slot.
        SharedSt::of(&c.seats[0]).put(&mut alt);
        let r = alt.round;
        c.seats[0] = alt;
        for &i in &alive {
            let g = c.take(i);
            let _ = g.set_ready(true);
            g.resolve_stash();
            g.dispatch(
                Hook::PrepEnd,
                &mut Ev {
                    round: Some(r),
                    ..Default::default()
                },
            );
            g.ps_end_prep();
        }
        after_prep_end(&mut c, &alive, r);
        c.set_all(|g| g.phase = Phase::HiddenCore);
        let mut left = team_lp;
        let out = run_boss_round(&mut c, sim, pairs, true, &mut left, lp_at_final);
        rows.push(
            json!({"index":k,"board":board,"victory":out.victory,"seconds":out.sec,
            "share":out.share,"teamLp":left,"damage":out.dmg}),
        );
    }
    crate::diy::put_view(tls);
    eprintln!(
        "ARK_HIDDEN {}",
        json!({"seed":seed,"chosen":chosen,"pairs":pairs,"teamLp":team_lp,"options":rows})
    );
}
