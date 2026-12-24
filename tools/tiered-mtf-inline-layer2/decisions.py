"""Five decision rules, paired by seed on the final update."""

import math
from statistics import mean, stdev

from tiered import ARMS, SEEDS, require


def paired(values):
    mu, sd = mean(values), stdev(values)
    # Two tails of Student's t with four degrees of freedom.
    if sd:
        t = abs(mu) * math.sqrt(5) / sd
        u = t / math.sqrt(4 + t * t)
        p = (1 - u) ** 2 * (1 + u / 2)
    else:
        p = float(mu == 0)
    return {"gains": values, "mean": mu, "sd": sd, "p": p}


def summarize(row):
    groups = {}
    require(len(row["runs"]) == 120, "fit count")
    for d in (64, 208):
        for name in ("grammar", "cpython"):
            rows = [r for r in row["runs"] if r["width"] == d and r["corpus"] == name]
            require(
                len({(r["params"], r["flops"], r["scored_bytes"]) for r in rows}) == 1,
                "budget",
            )
            by_arm = {}
            for arm in ARMS:
                group = [r for r in rows if r["arm"] == arm]
                require(tuple(r["seed"] for r in group) == SEEDS, "seed order")
                by_arm[arm] = [r["bpb"] for r in group]
            full = by_arm[ARMS[4]]
            groups[f"{d}_{name}"] = {
                "scores": {
                    a: {"mean": mean(v), "sd": stdev(v)} for a, v in by_arm.items()
                },
                "savings": {
                    a: paired([x - y for x, y in zip(v, full)])
                    for a, v in by_arm.items()
                    if a != ARMS[4]
                },
            }
    cp = groups["208_cpython"]["savings"]
    flat = cp[ARMS[0]]
    codec = row["corpora"]["cpython"]["splits"][1]
    exact = all(
        s["roundtrips"] == dict.fromkeys(ARMS, s["documents"])
        for m in row["corpora"].values()
        for s in m["splits"]
    )
    per_scale = {}
    for d in (64, 208):
        per_scale[str(d)] = {
            "merging": all(
                groups[f"{d}_{name}"]["savings"][ARMS[3]]["mean"] > 0
                for name in ("grammar", "cpython")
            ),
            "inline": groups[f"{d}_cpython"]["savings"][ARMS[2]]["mean"] > 0,
        }
    passed = {
        "codec": exact and codec["hit_rate"] >= 0.70 and codec["macro_ratio"] <= 0.65,
        "flat_and_null": flat["mean"] >= 0.03
        and flat["p"] < 0.01
        and cp[ARMS[5]]["mean"] >= 0.03,
        "entropy": cp[ARMS[1]]["mean"] > 0,
        "merging": all(x["merging"] for x in per_scale.values()),
        "inline": all(x["inline"] for x in per_scale.values()),
    }
    return {
        "groups": groups,
        "per_scale": per_scale,
        "gates": {k: "PASS" if v else "FAIL" for k, v in passed.items()},
        "verdict": "PASS" if all(passed.values()) else "FAIL",
    }
