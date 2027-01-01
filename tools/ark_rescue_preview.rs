// SPDX-License-Identifier: GPL-3.0-only
// Reuse the original seat reconstruction and fight scheduler. The first
// comparison knows just one shared context per alternative.
use super::{ResultRow, Value};

type Trial = [f64; 4];
type Options = [Option<Trial>; 6];

fn estimate(a: Trial, b: Trial, wins: usize, w: &[[f64; 2]; 7]) -> f64 {
    let d = b[0].min(1.5) - a[0].min(1.5);
    let x = [
        b[1],
        d,
        b[2] - a[2],
        d.max(0.0),
        d.min(0.0),
        b[1] * (wins as f64 / 6.0),
        if wins == 0 { b[1] } else { 0.0 },
    ];
    let head = |j: usize| x.iter().zip(w).map(|(v, p)| v * p[j]).sum::<f64>().max(0.0);
    head(0) - 1.25 * head(1)
}

pub(super) fn finish(
    q: &Value,
    rows: &mut [Options],
    lost: &[usize],
    run: impl Fn(&[(usize, Vec<usize>)], &[usize]) -> Option<Vec<ResultRow>>,
) -> Option<()> {
    let weights: [[f64; 2]; 7] = serde_json::from_value(q["weights"].clone()).ok()?;
    if q["version"] != "ark-rescue-1"
        || !(2..=5).contains(&rows.len())
        || !weights.iter().flatten().all(|v| v.is_finite())
    {
        return None;
    }
    let mut k = *lost.first()?;
    for &i in lost {
        if rows[0][i]?[0] > rows[0][k]?[0] {
            k = i;
        }
    }
    let jobs: Vec<_> = (1..rows.len()).map(|i| (i, vec![k])).collect();
    for (i, t, v) in run(&jobs, &[])? {
        if t != k || i == 0 || rows.get_mut(i)?[k].replace(v).is_some() {
            return None;
        }
    }
    let original = rows[0][k]?;
    let mut best = None;
    for (i, row) in rows.iter().enumerate().skip(1) {
        let score = estimate(original, row[k]?, 6 - lost.len(), &weights);
        if !score.is_finite() {
            return None;
        }
        if best.map_or(true, |(_, v)| score > v) {
            best = Some((i, score));
        }
    }
    let (j, _) = best?;
    let jobs: Vec<_> = (0..6).filter(|&i| i != k).map(|i| (j, vec![i])).collect();
    for (i, t, v) in run(&jobs, &[])? {
        if i != j || rows[j][t].replace(v).is_some() {
            return None;
        }
    }
    rows[j].iter().all(Option::is_some).then_some(())
}
