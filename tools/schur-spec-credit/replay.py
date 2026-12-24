"""Offline controller replay. One bit per proposed greedy token on a target prefix."""

from fractions import Fraction
from itertools import chain

POLICIES = (
    "serial",
    "static1",
    "static2",
    "static3",
    "static4",
    "streak",
    "aimd",
    "flat",
    "credit",
)
STRESS = ("zero", "periodic", "adaptive")


def replay(name, stream, law, measured=None):
    e, a, q = law
    budget = 12 * a
    deficit = cool = zeros = ticks = count = probes = 0
    width = 4
    accepted, trials = 2.1, 3.0
    elapsed = 0.0
    stress = isinstance(stream, str)
    episodes = [None] if stress else stream
    for bits in episodes:
        position = 0
        while position < (10000 if stress else len(bits)):
            if cool or name == "serial":
                k = 0
            elif name.startswith("static"):
                k = int(name[-1])
            elif name == "aimd":
                k = width
            elif name == "credit":
                cap = min(4, 1 + (budget - 1 - deficit) // a)
                p = accepted / trials
                k = max(
                    range(1, cap + 1),
                    key=lambda j: sum(p**i for i in range(j + 1)) / (q + e + a * j),
                )
            else:
                k = 4
            if not stress:
                # Do not propose beyond the final bonus token of a prompt.
                k = min(k, len(bits) - 1 - position)
            hits = 0
            if k:
                if not stress:
                    while hits < k and bits[position + hits] == "1":
                        hits += 1
                elif stream == "periodic":
                    hits = int(probes % 4 == 3)
                elif stream == "adaptive":
                    hits = int(
                        (name == "streak" and zeros == 3)
                        or (name == "aimd" and k == 3)
                        or (name == "credit" and deficit == budget - 1 and k == 1)
                    )
                probes += 1
            ticks += q + (e + a * k if k else 0)
            if measured:
                elapsed += measured[k]
            count += hits + 1
            position += 1 if stress else hits + 1
            if cool:
                cool -= 1
            elif k:
                if name == "streak":
                    zeros = 0 if hits else zeros + 1
                    if zeros == 4:
                        zeros, cool = 0, 8
                elif name == "aimd":
                    if not hits and width == 1:
                        cool = 8
                    width = min(4, width + 1) if hits else max(1, width - 1)
                elif name in ("flat", "credit"):
                    deficit = max(0, deficit + e + a * k - q * hits)
                    if deficit >= budget:
                        deficit, cool = budget - 1, 8
                    accepted = 0.92 * accepted + hits
                    trials = 0.92 * trials + min(k, hits + 1)
    if name == "credit" and stress:
        # Finite-horizon potential certificate in integer ticks.
        if 9 * ticks > (9 * q + e + a) * count + 9 * (budget - 1) + 8 * (e + a):
            raise ArithmeticError("credit potential exceeded")
    answer = dict(
        progress=count,
        ticks=ticks,
        throughput=q * count / ticks,
        slowdown=ticks / (q * count),
    )
    if measured:
        answer.update(
            predicted_tok_s=1e6 * count / elapsed,
            measured_cost_ratio=elapsed / (count * measured[0]),
        )
    return answer


def evaluate(traces, timing):
    if len(traces) != 128 or any(len(t) != 64 or set(t) - set("01") for t in traces):
        raise ValueError("expected 128 binary traces of length 64")
    ordered = sorted(traces, key=lambda s: s.count("1"), reverse=True)
    good = ordered[:32]

    def interleave(x, y):
        return list(chain.from_iterable(zip(x, y, strict=True)))

    streams = dict(
        live=traces,
        good=good,
        interleaved=interleave(good, ordered[-32:]),
        drought=interleave(good, ["0" * 64] * 32),
        code_math=interleave(traces[64:96], traces[:32]),
    )
    streams.update({s: s for s in STRESS})
    measured = [
        x + y for x, y in zip(timing["verify_us"], timing["draft_us"], strict=True)
    ]
    # Fit a nonnegative affine excess over the measured serial cost.
    q = 1000
    y = [q * (v / measured[0] - 1) for v in measured[1:]]
    a = max(1, round(sum((k - 3.5) * v for k, v in enumerate(y, 1)) / 17.5))
    e = max(0, round(sum(y) / 6 - 3.5 * a))
    if not e:
        a = max(1, round(sum(k * v for k, v in enumerate(y, 1)) / 91))

    def suite(law, hardware):
        e, a, q = law
        table = {
            key: {name: replay(name, bits, law, hardware) for name in POLICIES}
            for key, bits in streams.items()
        }
        metric = "predicted_tok_s" if hardware else "throughput"

        def rate(stream, name):
            return table[stream][name][metric]

        retain = rate("good", "credit") / max(
            rate("good", f"static{k}") for k in range(1, 5)
        )
        wins = {
            s: rate(s, "credit") > max(rate(s, "static4"), rate(s, "streak"))
            for s in ("interleaved", "drought", "code_math")
        }
        floor = 1 + Fraction(e + a, 9 * q)
        worst = max(table[s]["credit"]["slowdown"] for s in STRESS)
        result = dict(
            law=law,
            floor=str(floor),
            retention=retain,
            wins=wins,
            worst=worst,
            worst_over_floor=worst / float(floor),
            table=table,
        )
        if hardware:
            result["worst_measured_cost_ratio"] = max(
                table[s]["credit"]["measured_cost_ratio"] for s in STRESS
            )
        result["passed"] = (
            retain >= 0.97
            and wins["interleaved"]
            and wins["drought"]
            and worst <= 1.02 * float(floor)
        )
        return result

    canonical = suite((0, 1, 4), None)
    hardware = suite((e, a, q), measured)
    return dict(
        canonical=canonical,
        hardware=hardware,
        K3=canonical["passed"],
        acceptance={
            k: sum(t.count("1") for t in v) / (64 * len(v))
            for k, v in streams.items()
            if k not in STRESS
        },
    )
