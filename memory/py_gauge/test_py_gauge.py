"""Deterministic CPU-only unit and oracle tests for gauge-safe memory."""

import json
import math
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import codec
import gauge

ILLEGAL_MERGES = (
    (780, 768), (768, 780), (780, 769), (769, 780), (780, 770), (770, 780),
    (780, 771), (771, 780), (780, 772), (772, 780), (780, 773), (773, 780),
    (780, 774), (774, 780), (780, 775), (775, 780), (780, 776), (776, 780),
    (780, 778), (778, 780), (780, 779), (779, 780), (780, 777), (777, 780),
    (780, 0), (0, 780), (780, 511), (511, 780), (780, 552), (552, 780),
    (780, 553), (553, 780), (780, 603), (603, 780), (780, 605), (605, 780),
    (780, 635), (635, 780), (780, 637), (637, 780), (780, 570), (570, 780),
    (780, 556), (556, 780), (780, 558), (558, 780), (780, 573), (573, 780),
    (780, 525), (525, 780), (780, 522), (522, 780),
)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def paired(a, b):
    """Two-sided paired Student t, df = len(a) - 1, closed form."""
    vals = [x - y for x, y in zip(a, b, strict=True)]
    m = statistics.mean(vals)
    sd = statistics.stdev(vals)
    df = len(vals) - 1
    if sd == 0.0:
        return dict(mean=m, sd=sd, p=float(m == 0.0), gains=vals)
    t = abs(m) * math.sqrt(len(vals)) / sd
    q = math.hypot(t, math.sqrt(df))
    return dict(mean=m, sd=sd, p=2 / (q * (q + t)), gains=vals)


def check_units():
    raw = b"abc def  \xff\xfe=()[]{}\r\n alpha123"
    parts = list(codec.units(raw))
    check(b"".join(parts) == raw, "byte-preserving units")
    check(math.isclose(codec.bpb(100 * math.log(2), 100, 1), 2.28, abs_tol=1e-12), "bpb accounting")
    return len(parts)


def check_barrier_safe_l2():
    closed = [bytes([i]) for i in range(256)]
    blocked = codec.barriers(closed)
    check(codec.BASE + codec.CLOSED in blocked and codec.BASE + 10 in blocked, "barrier set")
    rejected = []
    for pair in ILLEGAL_MERGES:
        try:
            codec.safe_check([chr(pair[0]) + chr(pair[1])], closed)
        except ValueError:
            rejected.append(pair)
        else:
            raise ValueError(("illegal merge accepted", pair))
    check(len(rejected) == 52, "rejected merge count")
    good = chr(codec.BASE + 97) + chr(codec.BASE + 98)
    codec.safe_check([good, chr(codec.FIRST) * 2], closed)
    # Barrier translation must prevent a pair from spanning a forbidden symbol.
    events = [chr(codec.BASE + 97), chr(codec.BASE + 10), chr(codec.BASE + 98)]
    stream = codec.barrier_safe_stream(events, blocked)
    check(all(ord(c) not in blocked for c in stream), "barrier remained")
    counts = codec.pair_histogram(stream)
    check((codec.BASE + 97, codec.BASE + 98) not in counts, "cross-barrier pair counted")
    best, freq, used_blocked = codec.best_pair(
        [chr(codec.BASE + 97) * 4 + chr(codec.BASE + 98) * 4], closed
    )
    check(used_blocked == blocked, "pair barriers")
    check(best == (codec.BASE + 98, codec.BASE + 98) and freq == 3, "best pair")
    return len(rejected)


def check_gauge_oracle():
    direct = frozenset({b" "})
    a, b, c = b"x00000", b"y00000", b"z00000"
    seq = (
        [a, b, a, c, c, b, b" ", a]
        + [str(i + 10000000).encode() for i in range(100)]
        + [a, c]
    )
    base = list(gauge.trace(seq, direct))
    ref = list(gauge.reference_trace(seq, direct))
    check(len(base) == len(ref), "trace length")
    for i, (got, want) in enumerate(zip(base, ref, strict=True)):
        check(got[3] == want[3], ("tag", i))
        if want[0] == -math.inf:
            check(got[0] == -math.inf, ("prior", i))
        else:
            check(math.isclose(got[0], want[0], rel_tol=1e-12, abs_tol=1e-12), ("prior", i))
        check(math.isclose(got[1], want[1], rel_tol=1e-12, abs_tol=1e-12), ("count", i))
        check(math.isclose(got[2], want[2], rel_tol=1e-12, abs_tol=1e-12), ("recency", i))

    # Prefix causality: changing any future unit cannot change an earlier point.
    for i in range(len(seq)):
        alt = list(gauge.trace(seq[:i] + [b"unseen999"] * (len(seq) - i), direct))
        check(alt[:i] == base[:i], ("future leak", i))

    # Both mass distributions must normalize over seen units.
    mem = gauge.Memory()
    for i in range(1000):
        mem.update(i % 131)
        if i % 20 == 0:
            pcs, prs, _ = zip(*(mem.lookup(u) for u in mem.items), strict=True)
            check(abs(sum(pcs) - 1.0) < 1e-12, "count mass")
            check(abs(sum(prs) - 1.0) < 1e-12, "recency mass")
    # Planted faults in the oracle must be caught.
    faults = 0
    for label, i, col, value in (
        ("self_copy", 0, 1, 1.0),
        ("count", 2, 1, 0.1),
        ("decay", 2, 2, 1.0),
        ("rank_tag", 2, 3, 1),
        ("reset_leak", 0, 0, 0.0),
        ("future_odds", 1, 0, base[2][0]),
        ("stale_mass", 4, 2, 0.0),
        ("eviction", -1, 1, 0.0),
    ):
        bad = [list(x) for x in base]
        bad[i][col] = value
        try:
            for got, want in zip(bad, ref, strict=True):
                check(
                    got[3] == want[3]
                    and (got[0] == want[0] or math.isclose(got[0], want[0], rel_tol=1e-12, abs_tol=1e-12))
                    and math.isclose(got[1], want[1], rel_tol=1e-12, abs_tol=1e-12)
                    and math.isclose(got[2], want[2], rel_tol=1e-12, abs_tol=1e-12),
                    "oracle failed",
                )
        except ValueError:
            faults += 1
        else:
            raise ValueError(("undetected fault", label))
    check(faults == 8, "fault count")
    return len(seq), faults


def check_receipts():
    r = json.loads((HERE / "receipts.json").read_text())
    b = r["benchmarks"]
    check(r["weights"] == 0 and r["seeds"] == [17, 29, 43], "receipt header")
    mp = r["memory_parameters"]
    check(mp == {"discount": gauge.D, "concentration": gauge.THETA, "recency_decay": gauge.RHO}, "memory parameters")
    results = {k: v["result"] for k, v in b.items()}
    gates = list(r["verdict_by_benchmark"].values())
    check(gates.count("PASS") == 2 and gates.count("FAIL") == 2, "verdict count")
    check(list(results.values()).count("PASS") == 2 and list(results.values()).count("FAIL") == 1, "group count")
    conf = b["beyond_window_confound_control"]
    for case in ("english", "code"):
        check(math.isclose(conf["generic_prior_share"][case] + conf["genuine_document_memory_share"][case], 1.0, abs_tol=1e-12), "decomposition")
        check(conf["unrelated_cache_swap_collapse_bpb"][case] < 0, "swap collapse")
        check(conf["swapped_cache_still_beats_empty_bpb"][case] > 0, "remaining prior")
    check(conf["complete_collapse"] is False, "collapse honesty")
    safe = b["gauge_safe_l2"]
    for scope in ("doc", "reset"):
        check(safe["code"][scope]["original_l2"] < 0 < safe["code"][scope]["safe_l2"], "code sign flip")
        check(safe["english"][scope]["safe_l2"] > 0, "english sign")
    full = b["cold_start_and_full_document"]
    n_pairs = 0
    for group in ("paired_against_static_sliding", "paired_against_document_l2"):
        for case, stats in full[group].items():
            calc = paired(stats["gains"], [0.0] * len(stats["gains"]))
            check(math.isclose(calc["mean"], stats["mean"], abs_tol=1e-12), ("paired mean", group, case))
            check(math.isclose(calc["sd"], stats["sd"], abs_tol=1e-12), ("paired sd", group, case))
            check(math.isclose(calc["p"], stats["p"], rel_tol=1e-10, abs_tol=1e-14), ("paired p", group, case))
            n_pairs += 1
    check(full["required_p"] == 0.001 and all(full["paired_against_document_l2"][c]["p"] > 0.001 for c in ("wiki", "cpython")), "gate fail honesty")
    pdoc = full["per_document_paired_against_document_l2"]
    check(all(pdoc[c] < 1e-20 for c in ("english", "code")) and full["critical_t_df2"] == 31.60, "per-document contrast")
    check(full["english_cold_start_embedding_share"] > 0.19 and full["english_static_8192_embedding_share"] > 0.69, "cold start trade-off")
    check(all(v == 502 for v in full["causal_checks_per_case"].values()), "causal checks")
    check(full["illegal_merges_rejected"] == len(ILLEGAL_MERGES), "merge count receipt")
    return n_pairs


if __name__ == "__main__":
    n_units = check_units()
    n_merges = check_barrier_safe_l2()
    n_seq, n_faults = check_gauge_oracle()
    n_pairs = check_receipts()
    print(
        f"py_gauge: units={n_units} merges={n_merges} oracle={n_seq} "
        f"faults={n_faults} paired={n_pairs} PASS"
    )
