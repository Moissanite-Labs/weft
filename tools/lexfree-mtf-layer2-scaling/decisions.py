"""Fixed design and paired tests. Positive differences favour the merged stream."""

import math
from statistics import mean, stdev

from codec import ARMS, SEEDS, require

SCALES = {171: (48, 80), 512: (96, 208), 1510: (192, 328), 4500: (336, 728)}
DATA = ("wiki", "cpython")
T, STEPS, BATCH = 96, 320, 30


def design():
    for scale in SCALES:
        for name in DATA:
            full = scale == 1510 or (scale == 171 and name == "wiki")
            for seed in SEEDS[: 5 if full else 3]:
                for i in range(6) if full else (1, 4):
                    yield scale, name, seed, i


def shape(scale, i):
    d, f = SCALES[scale]
    v = (512, 2048, 512, 1024, 1024, 1024)[i]
    return d, f + (2048 - v) // 8, v


def cost(scale, i):
    d, f, v = shape(scale, i)
    upper = 64 if i == 2 else T
    return 6 * (
        sum(n * (4 * d * d + 2 * d * f + 2 * n * d) for n in (T, upper, upper, T))
        + T * d * v
    )


def blocks(scale, i):
    return round(STEPS * BATCH * cost(scale, 0) / cost(scale, i))


def paired(values):
    n = len(values)
    mu, sd = mean(values), stdev(values)
    require(n in (3, 5), "seed count")
    if sd:
        t = abs(mu) * math.sqrt(n) / sd
        # Closed forms for Student's distribution with 2 and 4 degrees of freedom.
        u = t / math.sqrt(n - 1 + t * t)
        p = 1 - u if n == 3 else (1 - u) ** 2 * (1 + u / 2)
    else:
        p = float(mu == 0)
    return dict(mean=mu, sd=sd, p=p, gains=values)


def crossings(curve, target):
    # Include all crossings, even for a nonmonotone curve. Never extend an edge.
    out = []
    for left, right in zip(curve, curve[1:]):
        lo, hi = left["bpb"], right["bpb"]
        if min(lo, hi) <= target["bpb"] <= max(lo, hi):
            for t in [0, 1] if lo == hi else [(target["bpb"] - lo) / (hi - lo)]:
                out.append(
                    {
                        k: left[k] * (right[k] / left[k]) ** t / target[k]
                        for k in ("params", "flops")
                    }
                )
    return out


def scaling(groups, name):
    curves = {}
    for i in (1, 4):
        curve = []
        for scale in SCALES:
            g = groups[f"{name}_{scale}"]
            scores = g["scores"][ARMS[i]]["values"][:3]
            curve.append(
                dict(
                    scale=scale,
                    bpb=mean(scores),
                    sd=stdev(scores),
                    params=g["params"],
                    flops=g["flops"],
                )
            )
        curves[ARMS[i]] = curve
    for i in (1, 4):
        for target in curves[ARMS[i]]:
            target["other_over_this"] = crossings(curves[ARMS[5 - i]], target)
    return curves


def reuse(row):
    docs = row["corpora"]["wiki"]["splits"]["test"]["by_document"]
    runs = [r for r in row["runs"] if r["corpus"] == "wiki" and r["scale"] == 1510]
    samples = []
    for j, d in enumerate(docs):
        rate = (d.get("hot", 0) + d.get("warm", 0)) / sum(
            d.get(k, 0) for k in ("new", "hot", "warm", "far")
        )
        a, b = [
            mean(r["doc_nats"][j] for r in runs if r["arm"] == ARMS[i]) for i in (1, 4)
        ]
        samples.append([rate, (a - b) / math.log(2) / d["bytes"]])
    wins = [x for x, y in samples if y > 0]
    losses = [x for x, y in samples if y <= 0]
    return dict(
        by_article=samples,
        wins=len(wins),
        min_win=min(wins, default=None),
        max_nonwin=max(losses, default=None),
        separable=bool(wins and losses and min(wins) > max(losses)),
    )


def summarize(row):
    runs = row["runs"]
    require(
        [(r["scale"], r["corpus"], r["seed"], ARMS.index(r["arm"])) for r in runs]
        == list(design()),
        "fit matrix",
    )
    groups = {}
    for scale in SCALES:
        for name in DATA:
            subset = [r for r in runs if r["scale"] == scale and r["corpus"] == name]
            require(len({r["params"] for r in subset}) == 1, "unequal parameters")
            vals = {a: [r["bpb"] for r in subset if r["arm"] == a] for a in ARMS}
            full = vals[ARMS[4]]
            groups[f"{name}_{scale}"] = dict(
                params=subset[0]["params"],
                flops=blocks(scale, 4) * cost(scale, 4),
                scores={
                    a: dict(mean=mean(v), sd=stdev(v), values=v)
                    for a, v in vals.items()
                    if v
                },
                savings={
                    a: paired([x - y for x, y in zip(v, full, strict=True)])
                    for a, v in vals.items()
                    if v and a != ARMS[4]
                },
            )

    def beats(name, i, margin=0, p=0.01, scale=1510):
        s = groups[f"{name}_{scale}"]["savings"][ARMS[i]]
        return (
            s["mean"] > 0
            and s["mean"] >= margin
            and s["p"] < p
            and (scale != 4500 or min(s["gains"]) > 0)
        )

    exact = all(
        s["arms"][a]["roundtrips"] == s["documents"]
        for name in DATA
        for s in row["corpora"][name]["splits"].values()
        for a in ARMS
    )
    passed = dict(
        codec=exact,
        english=beats("wiki", 0, 0.02) and beats("wiki", 1, 0.02) and beats("wiki", 5),
        cpython=beats("cpython", 1, 0.15) and beats("cpython", 2),
        merging=all(beats(n, 3, p=0.05) for n in DATA),
        persistence=any(beats(n, 1, p=0.05, scale=4500) for n in DATA),
    )
    return dict(
        groups=groups,
        scaling={n: scaling(groups, n) for n in DATA},
        reuse=reuse(row),
        gates={k: "PASS" if v else "FAIL" for k, v in passed.items()},
        verdict="PASS" if all(passed.values()) else "FAIL",
    )
