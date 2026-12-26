"""Estimate bias: log(actual/estimate) ~ Normal(mu, sigma^2) with a normal-inverse-gamma prior."""
import math
import random
from dataclasses import dataclass
from statistics import NormalDist

MIN_PER_KIND = 3
CLAMP = (0.2, 10.0)
FLOOR = 0.1  # an open task always has at least this share of its estimate left
_STD = NormalDist()
_FAR = 40.0


@dataclass(frozen=True)
class Posterior:
    mu: float
    kappa: float
    alpha: float
    beta: float
    n: int


PRIOR = Posterior(math.log(1.5), 1.0, 2.0, 0.25, 0)


def update(prior: Posterior, log_ratios: list[float]) -> Posterior:
    n = len(log_ratios)
    if n == 0:
        return prior
    xbar = sum(log_ratios) / n
    ss = sum((x - xbar) ** 2 for x in log_ratios)
    kappa = prior.kappa + n
    return Posterior(
        mu=(prior.kappa * prior.mu + n * xbar) / kappa,
        kappa=kappa,
        alpha=prior.alpha + n / 2,
        beta=prior.beta + ss / 2 + prior.kappa * n * (xbar - prior.mu) ** 2 / (2 * kappa),
        n=prior.n + n,
    )


def posteriors(ratios: list[tuple[str, float]]) -> dict[str, Posterior]:
    by_kind: dict[str, list[float]] = {}
    for kind, r in ratios:
        by_kind.setdefault(kind, []).append(math.log(r))
    post = {"*": update(PRIOR, [x for xs in by_kind.values() for x in xs])}
    post.update({k: update(PRIOR, xs) for k, xs in by_kind.items() if len(xs) >= MIN_PER_KIND})
    return post


def for_kind(post: dict[str, Posterior], kind: str) -> Posterior:
    return post.get(kind, post["*"])


def draw(p: Posterior, rng: random.Random) -> tuple[float, float]:
    """One plausible (mu, sigma) of the log ratio. Everything of a kind in one simulated future shares it."""
    sigma = math.sqrt(p.beta / max(rng.gammavariate(p.alpha, 1), 1e-12))
    return rng.gauss(p.mu, sigma / math.sqrt(p.kappa)), sigma


def _z(logged_ratio: float, mu: float, sigma: float) -> float:
    return (math.log(logged_ratio) - mu) / sigma if logged_ratio > 0 else -math.inf


def survival(logged_ratio: float, mu: float, sigma: float) -> float:
    """How likely a task is to still be open after logged/estimate = logged_ratio."""
    return 0.5 * math.erfc(_z(logged_ratio, mu, sigma) / math.sqrt(2))


def ratio_beyond(logged_ratio: float, mu: float, sigma: float, u: float) -> float:
    """The ratio a share u of the way through those past logged_ratio; u is a uniform draw, or 0.5 for the median."""
    tail = survival(logged_ratio, mu, sigma) * (1 - u)
    # so deep in the tail that the normal's inverse has no digits left: there it falls off like an exponential
    z = (-_STD.inv_cdf(tail) if 1e-300 < tail < 1
         else -_FAR if tail >= 1 else _z(logged_ratio, mu, sigma))
    x = min(mu + sigma * z, 50.0)  # exp overflows past 709; e^50 is far beyond the clamp
    return min(max(math.exp(x), CLAMP[0]), CLAMP[1])


def left_min(p: Posterior, est_min: int, logged_min: int) -> float:
    """Median minutes still to go, given what is logged and that the task isn't finished yet."""
    scale = math.sqrt(p.beta * (p.kappa + 1) / (p.alpha * p.kappa))
    total = est_min * ratio_beyond(logged_min / est_min, p.mu, scale, 0.5)
    return max(total - logged_min, FLOOR * est_min)


def median_ratio(p: Posterior) -> float:
    return math.exp(p.mu)
