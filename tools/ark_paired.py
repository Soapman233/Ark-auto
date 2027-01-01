"""Paired opening outcomes, including large offline cohorts. Standard library only."""
from math import exp, expm1, fsum, log, log1p


def _sign(gains, losses):
    """Twice the smaller inclusive Binomial(d, 1/2) tail, capped at one."""
    d = gains + losses
    k = min(gains, losses)
    if k == d // 2:
        return 1.0
    # Keep the numerator exact even when the individual terms exceed binary64.
    total = term = 1
    for i in range(1, k + 1):
        term = term * (d - i + 1) // i
        total += term
    return (2 * total) / (1 << d)


def _tail(count, n, p):
    """P(X >= count). Scale by the modal mass so both recurrences decrease."""
    q = 1.0 - p
    mode = min(n, int((n + 1) * p))
    below, above = [], []
    (above if mode >= count else below).append(1.0)
    # At most n smaller terms remain. Discard < 1e-24 mass per direction.
    cutoff = 1e-24 / n
    term = 1.0
    for i in range(mode, 0, -1):
        term *= (i * q) / ((n - i + 1) * p)
        if term < cutoff:
            break
        (above if i > count else below).append(term)
    term = 1.0
    for i in range(mode, n):
        term *= ((n - i) * p) / ((i + 1) * q)
        if term < cutoff:
            break
        (above if i + 1 >= count else below).append(term)
    high = fsum(above)
    return high / (high + fsum(below))


def _lower(count, n):
    """Lower Clopper-Pearson endpoint at 97.5% two-sided coverage."""
    if count == 0:
        return 0.0
    if count == 1:
        return -expm1(log1p(-0.0125) / n)
    if count == n:
        return exp(log(0.0125) / n)
    lo, hi = 0.0, 1.0
    for _ in range(64):
        p = (lo + hi) / 2
        if p == lo or p == hi:
            break
        if _tail(count, n, p) < 0.0125:
            lo = p
        else:
            hi = p
    return (lo + hi) / 2


def paired(before, after):
    """Compare booleans per opening. Ties count in the intervals, not the sign test."""
    n = len(before)
    if not n or n != len(after) or any(type(x) is not bool for v in (before, after) for x in v):
        raise ValueError("Missing pairs or non-boolean result")
    gains = sum(y and not x for x, y in zip(before, after))
    losses = sum(x and not y for x, y in zip(before, after))
    # Bonferroni: two 97.5% marginal intervals give at least 95% joint coverage.
    lower = {k: _lower(k, n) for k in {gains, losses, n - gains, n - losses}}
    return dict(n=n, original=sum(before), candidate=sum(after), gains=gains, losses=losses,
                delta=(gains-losses)/n, exactSignP=_sign(gains, losses),
                lower95=fsum((lower[gains], lower[n-losses], -1.0)),
                upper95=fsum((1.0, -lower[n-gains], -lower[losses])))
