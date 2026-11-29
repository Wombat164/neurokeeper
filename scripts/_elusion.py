"""Elusion sampling: size the sample from the assertion, and report the bound as a number.

An elusion sample is a sample of the DISCARD pile. It measures the miss rate among items the
pipeline decided not to surface, which is the only way to learn anything about silence: the things
a review never sees are exactly the things its own ranking cannot tell you about.

This module exists because a sample was drawn without doing the arithmetic first. Twenty-five draws
per stratum, zero misses, reported as "bounds the error". It does bound it, at roughly 12 percent,
which is not a bound anyone would act on. The number needed for a 2 percent assertion is about 150.

The discipline the e-discovery literature enforces, under adversarial scrutiny, and the reason it is
worth copying: decide the assertion FIRST, derive n from it, then sample. Sampling first and
describing the result afterwards always produces a sentence that sounds like evidence.

  rule of three   zero events in n draws bounds the rate at about 3/n at 95 percent confidence
  Wilson interval a proportion interval that stays sane at zero events and small n, unlike the
                  normal approximation, which returns a zero-width interval for zero events and is
                  therefore worse than useless exactly where this module is used

No estimator here invents precision. Every function returns a bound or an interval, never a point
estimate dressed as a measurement.
"""
import math

DEFAULT_CONFIDENCE = 0.95

# z for a two-sided interval at the given confidence. Table rather than an inverse-normal
# implementation: three values cover every use here, and a wrong quantile is a silent error.
_Z = {0.90: 1.6449, 0.95: 1.9600, 0.99: 2.5758}


def z_for(confidence: float) -> float:
    if confidence not in _Z:
        raise ValueError(f"confidence must be one of {sorted(_Z)}, got {confidence}")
    return _Z[confidence]


def sample_size_for_bound(max_rate: float, confidence: float = DEFAULT_CONFIDENCE) -> int:
    """Draws needed so that ZERO observed misses bounds the true rate at `max_rate`.

    From the rule of three generalised: with 0 events, the upper bound is 1 - (1-c)^(1/n), so
    n = ln(1-c) / ln(1-max_rate). Answers the question that should be asked before sampling:
    "how many do I have to read to be able to say what I want to say".
    """
    if not 0 < max_rate < 1:
        raise ValueError("max_rate must be a proportion strictly between 0 and 1")
    z_for(confidence)
    return math.ceil(math.log(1 - confidence) / math.log(1 - max_rate))


def zero_miss_bound(n: int, confidence: float = DEFAULT_CONFIDENCE) -> float:
    """The rate a clean sample of n actually bounds. The inverse of the above, for reporting."""
    if n <= 0:
        return 1.0
    z_for(confidence)
    return 1 - (1 - confidence) ** (1.0 / n)


def wilson_interval(misses: int, n: int, confidence: float = DEFAULT_CONFIDENCE) -> tuple:
    """(low, high) for the miss rate. Correct at zero events, where the normal approximation is not.

    The normal approximation gives a zero-width interval when misses == 0, which reads as certainty
    and is the single most misleading output this module could produce.
    """
    if n <= 0:
        return (0.0, 1.0)
    z = z_for(confidence)
    p = misses / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def plan(strata: dict, max_rate: float, confidence: float = DEFAULT_CONFIDENCE) -> dict:
    """A sampling plan: per stratum, how many draws the assertion needs and whether it is possible.

    `strata` maps a name to its population size. A stratum smaller than the required n cannot
    support the assertion by sampling, and says so instead of returning a number that looks fine.
    Censusing it is the honest alternative and is reported as such.
    """
    need = sample_size_for_bound(max_rate, confidence)
    out = {"assertion": {"max_rate": max_rate, "confidence": confidence, "n_per_stratum": need},
           "strata": {}}
    for name, size in strata.items():
        if size <= 0:
            out["strata"][name] = {"population": size, "draws": 0, "method": "empty"}
        elif size <= need:
            out["strata"][name] = {"population": size, "draws": size, "method": "census",
                                   "note": "smaller than the sample the assertion needs; read it all"}
        else:
            out["strata"][name] = {"population": size, "draws": need, "method": "sample"}
    return out


def report(name: str, misses: int, n: int, confidence: float = DEFAULT_CONFIDENCE) -> str:
    """One line stating what a result does and does not support."""
    if n <= 0:
        return f"{name}: nothing sampled, nothing bounded"
    low, high = wilson_interval(misses, n, confidence)
    pct = int(confidence * 100)
    if misses == 0:
        return (f"{name}: 0 misses in {n}, which bounds the miss rate at "
                f"{zero_miss_bound(n, confidence):.1%} ({pct}% confidence). "
                f"Zero found is not zero present.")
    return (f"{name}: {misses} miss(es) in {n}, rate {misses / n:.1%}, "
            f"{pct}% interval {low:.1%} to {high:.1%}")
