// SPDX-License-Identifier: GPL-3.0-only
// Appended to the verified offline overflow adapter. NORMAL maps the v3_1_1
// one-based operator vocabulary (ordinary or elite) to its ordinary identity.
fn card_grant(tok: &Toks, c: &Cand, j: usize) -> usize {
    if c.t != T_EQUIP || c.i != 92 {
        return grant(c);
    }
    let Act::Equip(item_uid, target_uid) = c.act else { panic!("invalid mimic") };
    let [target, item] = tok.ptr[j];
    assert!(target_uid > 0 && item_uid > 0 && target > 0 && item > 0);
    let unit = target as usize * TI;
    let object = item as usize * TI;
    assert!(tok.i[unit] == TY_UNIT && tok.i[unit + 1] as u16 == c.b && c.b > 0);
    assert!(tok.i[object] == TY_ITEM && tok.i[object + 1] == 92);
    let normal = NORMAL[c.b as usize];
    // effects.rs uses the target's base but counts ordinary units only, across
    // board, hand and temporary holdings. Another operator's pair is irrelevant.
    let copies = tok.i.chunks_exact(TI)
        .filter(|u| u[0] == TY_UNIT && u[1] as u16 == normal).count();
    usize::from(copies < 2)
}
