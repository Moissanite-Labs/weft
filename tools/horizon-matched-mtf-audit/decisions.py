"""Fixed seed pairing and two-sided tests for ideal bits per raw byte."""

import math
from statistics import mean, stdev
from scipy.special import stdtr
from codec import ARMS, SEEDS, require

GROUPS = {"wiki_256": (10, 8), "cpython_256": (5, 7), "wiki_512": (3, 7)}
STEPS = 300
CONTRASTS = {
    "Delta_symbolic": (0, 2),
    "Delta_L2": (2, 3),
    "Delta_horizon": (3, 6),
    "static_gain": (0, 1),
    "vs2048": (0, 3),
    "vs8192": (1, 3),
    "vs_shuffle": (4, 3),
    "doc_L2": (5, 6),
    "total": (0, 6),
    "doc_vs_shuffle": (7, 6),
    "doc_vs8192": (1, 6),
}


def design():
    for case, (n, m) in GROUPS.items():
        for seed in SEEDS[:n]:
            for i in range(m):
                yield case, seed, i


def shape(case, i):
    length = int(case.split("_")[1])
    v = (2048, 8192)[i] if i < 2 else 1024
    d = 128
    f = 928 + (2048 - v + 256 - length) // 8
    return length, 3072 // length, d, f, v


def budget(case, i):
    t, b, d, f, v = shape(case, i)
    weights = d * (16 * d + 8 * f + v)
    return dict(
        params=weights + d * (19 + t),
        embedding=(v + 1) * d,
        steps=STEPS,
        train_positions=STEPS * t * b,
        dense_flops=6 * STEPS * t * b * (weights + 8 * t * d),
    )


def paired(values):
    n = len(values)
    require(n in {3, 5, 10}, "seed count")
    mu, sd = mean(values), stdev(values)
    p = float(2 * stdtr(n - 1, -abs(mu) * math.sqrt(n) / sd)) if sd else float(mu == 0)
    require(math.isfinite(mu) and 0 <= p <= 1, "paired test")
    return dict(mean=mu, sd=sd, p=p, gains=values)


def summarize(row):
    runs = row["runs"]
    require(
        [(r["case"], r["seed"], ARMS.index(r["arm"])) for r in runs] == list(design()),
        "fit matrix",
    )
    groups = {}
    for case, (n, m) in GROUPS.items():
        subset = [r for r in runs if r["case"] == case]
        require(
            len({(r["params"], r["dense_flops"]) for r in subset}) == 1,
            "matched budget",
        )
        scores = [[r["bpb"] for r in subset if r["arm"] == a] for a in ARMS[:m]]
        tests = {
            k: paired([x - y for x, y in zip(scores[i], scores[j], strict=True)])
            for k, (i, j) in CONTRASTS.items()
            if max(i, j) < m
        }
        terms = ("Delta_symbolic", "Delta_L2", "Delta_horizon")
        for j in range(n):
            require(
                math.isclose(
                    sum(tests[k]["gains"][j] for k in terms),
                    tests["total"]["gains"][j],
                    abs_tol=1e-12,
                ),
                "sum",
            )
        total = tests["total"]["mean"]
        shares = {k: tests[k]["mean"] / total if total else None for k in terms}
        groups[case] = dict(
            means={a: mean(s) for a, s in zip(ARMS[:m], scores, strict=True)},
            tests=tests,
            shares=shares,
        )

    def beats(case, k, margin=0, p=0.01):
        s = groups[case]["tests"][k]
        return s["mean"] > 0 and s["mean"] >= margin and s["p"] < p

    exact = all(
        a["roundtrips"] == s["documents"]
        for c in row["corpora"].values()
        for s in c["splits"].values()
        for a in s["arms"].values()
    )
    checks = dict(
        recovery_and_reset=exact and row["isolation"] > 0,
        static=all(
            beats("wiki_256", k, 0.15, 0.001) and beats("cpython_256", k, 0.20)
            for k in ("vs2048", "vs8192")
        ),
        merging=all(
            beats("wiki_256", k)
            for k in ("Delta_L2", "vs_shuffle", "doc_L2", "doc_vs_shuffle")
        ),
        horizon=all(
            math.isfinite(groups[c]["tests"]["Delta_horizon"]["p"])
            and groups[c]["shares"]["Delta_horizon"] is not None
            for c in ("wiki_256", "wiki_512")
        ),
    )
    return dict(
        groups=groups,
        gates={k: "PASS" if v else "FAIL" for k, v in checks.items()},
        verdict="PASS" if all(checks.values()) else "FAIL",
    )
