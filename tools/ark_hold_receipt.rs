// SPDX-License-Identifier: GPL-3.0-only
// This module is appended to the isolated simulation copy of coop.rs.
// Read-only snapshots around prep_step and end-of-preparation automatic sales.
fn ark_receipt(g: &Game, sh: &Shared, step: usize, point: &str, act: Option<&Act>, ok: bool) {
    if g.band_id.as_deref() != Some("band_bonus") {
        return;
    }
    let cards: Vec<_> = g
        .chess_locations()
        .into_iter()
        .map(|loc| {
            let unit = g.at(loc);
            let zone = match loc {
                Loc::Board(_) => 1,
                Loc::Hand(_) => 2,
                Loc::Temp(_) => 3,
                Loc::Equipped { .. } => unreachable!(),
            };
            (unit.uid, sh.tabs.vocab.chess_idx[unit.id as usize], zone)
        })
        .collect();
    eprintln!(
        "ARK_SEAT {}",
        json!({
            "seed":g.seed, "round":g.round, "step":step, "point":point,
            "act":act.map(|a| a.json()), "ok":ok, "sold":g.stats.sells,
            "gold":g.funds, "room":g.hand.iter().filter(|p| p.is_none()).count(),
            "cards":cards, "offers":g.offers.len(), "overflow":!g.temp_empty()
        })
    );
}
