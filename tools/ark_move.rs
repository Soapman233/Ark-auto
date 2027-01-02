// SPDX-License-Identifier: GPL-3.0-only
// Offline training. Prepare at most four moves before consulting any partner
// or simulating combat. No search eligibility gate based on a team preview.
use super::*;
use crate::layout::{board_plan, sig};
use crate::prepjson::{board, game, state};
use crate::teach::{gen_local, put_plan, Plan};

include!("moves.inc");

fn propose(sh: &Shared, mut seat: Value) -> Vec<Plan> {
    let obj = seat.as_object_mut().unwrap();
    for key in [
        "seed", "rng", "uidSeq", "pool", "stats", "diyStock", "counters",
    ] {
        obj.remove(key);
    }
    let last = seat["picks"][15].clone();
    let mut picks = vec![Value::Null; 15];
    picks.push(last);
    seat["picks"] = Value::Array(picks);
    let g = game(sh, &seat).unwrap();
    moves(&g)
}

pub(super) fn run<'d>(sh: &Shared, c: &mut Coop<'d>, _: &SimCtx, _: f64) -> Vec<Game<'d>> {
    let g = &c.seats[0];
    if !g.alive || !g.board.v.iter().any(|p| p.1.kind == Kind::Chess) {
        eprintln!("ARK_MOVE_SKIP absent");
        return vec![];
    }
    assert!(no_autosell() && leader::cfg().is_none());
    assert_eq!(g.band_id.as_deref(), Some("band_bonus"));
    let saved = crate::diy::take_view();
    crate::diy::put_view(seat_view(g));
    let plans = propose(sh, state(g));
    crate::diy::put_view(seat_view(g));
    let mut choices = vec![cap_clone(g)];
    assert_eq!(sig(&plans[0]), sig(&board_plan(g)));
    for p in plans.into_iter().skip(1) {
        let mut copy = cap_clone(g);
        assert!(put_plan(&mut copy, &p));
        assert_eq!(sig(&board_plan(&copy)), sig(&p));
        choices.push(copy);
    }
    let options: Vec<_> = choices.iter().map(board).collect();
    eprintln!("ARK_MOVE {}", json!(options));
    let mode = std::env::var("ARK_SCOUT").unwrap();
    if mode != "observe" && mode != "labels" {
        let i = mode.parse::<usize>().unwrap();
        assert!(i > 0);
        c.seats[0] = cap_clone(&choices[i]);
    }
    eprintln!("ARK_BOARD {}", board(&c.seats[0]));
    crate::diy::put_view(saved);
    if mode == "labels" {
        choices
    } else {
        vec![]
    }
}
