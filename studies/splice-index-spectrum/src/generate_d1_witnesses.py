#!/usr/bin/env python3
"""Deterministic exact-integer witness generator for the splice-index study.

Writes raw JSON witnesses under data/. It writes no score of any kind and never touches the
verdict, the router log or the Lean axiom receipt. The verifier shares no code with this file.
Everything is integer or Fraction arithmetic. There is no randomness and no clock.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import sys
from fractions import Fraction
from math import gcd
from pathlib import Path
from typing import Any


class GenerateError(Exception):
    pass


def check(cond: bool, message: str) -> None:
    if not cond:
        raise GenerateError(message)


def relu(x: Any) -> Any:
    return x if x > 0 else 0


def dot(u: Any, v: Any) -> Any:
    return sum(a * b for a, b in zip(u, v))


def inverse(x: Fraction) -> Fraction:
    return Fraction(x.denominator, x.numerator)


def common_denominator(values: Any) -> int:
    den = 1
    for v in values:
        d = Fraction(v).denominator
        den = den * d // gcd(den, d)
    return den


def primitive(values: Any) -> list:
    """Smallest integer vector on the same ray."""
    den = common_denominator(values)
    ints = [int(Fraction(v) * den) for v in values]
    g = 0
    for v in ints:
        g = gcd(g, v)
    return [v // g for v in ints] if g else ints


# ------------------------------------------------- hosts from repeated-edit paths

# Each row lists the hidden weights and then the edit of that row.
TRIPLE_ENDPOINTS = (
    (5, -2, -7, 3), (8, -7, -6, -8), (6, -1, 6, 0), (1, 0, 1, -5), (7, -4, 4, -1), (2, -1, 1, 3),
    (7, 5, 6, -7), (-2, 8, -8, -3), (-3, 4, 1, -3), (-5, 6, 7, -4), (1, 6, -6, -8), (2, 5, -7, -2),
    (-1, 7, 2, 4), (-1, 4, 4, 1), (6, 4, 6, -1), (6, -1, -2, -3), (4, 1, 1, 5), (6, 0, -8, 3),
    (-2, 7, 6, -6),
)
HALF_TWO = (
    (6, -5, -1), (-4, 4, 1), (-3, 1, -2), (5, -4, -3), (-3, 5, 4), (1, 1, -3),
)
HALF_THREE = (
    (1, 0, -1), (0, 5, -1), (-1, 6, 1), (-8, 1, -1), (-6, 7, -1), (7, -6, -1), (-2, 4, 1), (1, 9, -1),
    (-2, 1, 1), (7, -1, -1), (-9, 9, -1), (-1, 7, 1), (0, 1, -1), (0, 7, 1), (4, 11, -3), (-2, 1, -2),
    (3, -2, -2), (9, -8, -3), (-10, 13, -4), (-5, 1, -3), (2, 8, -3), (-1, 4, 4),
)
TRIANGLE = (
    (2, -6, 1), (4, -5, 1), (1, 5, 4), (4, -5, 3), (-10, 9, -4), (11, 1, -3), (1, 10, -4), (-9, 1, 4),
    (7, 1, -3), (1, 11, -4), (-2, 1, 3),
)
SQUARE = (
    (-12, 12, 3, -1), (12, -5, 1, -1), (13, -12, 7, 1), (-13, 9, 6, 1), (-11, -11, 13, -1), (9, 7, -1, 1),
    (11, 11, -10, -1), (10, 2, 0, -1), (-11, -4, 13, -1), (6, -5, 1, 1), (1, 7, 0, 1), (-8, -2, 11, -1),
    (1, 12, 0, -1), (-9, -1, 10, -1), (-12, 9, 10, 1), (-7, 7, 1, -1),
)
INTERIOR = (
    (1, -5, 5, -1), (-3, 0, 8, -1), (4, 6, -8, -1), (8, -4, 1, 1), (-4, -2, 7, 1), (4, 1, -2, 1),
    (-4, -2, 7, -1), (1, -2, 7, -1), (-1, -2, 4, -1), (6, -1, 3, 1), (-2, 4, 3, 1), (-2, 8, 7, -1),
    (1, 4, -1, -1), (3, -4, 3, 1), (1, 0, 1, -1), (6, 9, 1, -2), (12, 6, -1, 3),
)


def path_rows(short: tuple, direction: tuple) -> list:
    """Rows whose edits are multiples of one input direction."""
    d = len(direction)
    return [(list(r[:d]), [r[d] * v for v in direction]) for r in short]


def path_activations(anchors: list, rows: list, t: int) -> list:
    return [[relu(dot(w, a) + t * dot(e, a)) for a in anchors] for w, e in rows]


def annihilator_readout(anchors: list, rows: list, last: int) -> tuple:
    """Basis of all readout rows that see no change after 1..last copies.

    Returns the readout, the indices of the free rows and the dependent rows."""
    levels = [path_activations(anchors, rows, t) for t in range(last + 1)]
    count = len(rows)
    increments = [
        [levels[t][r][a] - levels[0][r][a] for t in range(1, last + 1) for a in range(len(anchors))]
        for r in range(count)
    ]
    reduced: list = []
    free: list = []
    expression: dict = {}
    for r in range(count):
        v = [Fraction(x) for x in increments[r]]
        used: dict = {}
        for pivot, w, mix in reduced:
            k = v[pivot]
            if k:
                v = [x - k * y for x, y in zip(v, w)]
                for q, z in mix.items():
                    used[q] = used.get(q, Fraction(0)) + k * z
        pivot = next((j for j, x in enumerate(v) if x), None)
        if pivot is None:
            expression[r] = used
            continue
        k = inverse(v[pivot])
        mix = {q: -z * k for q, z in used.items()}
        mix[r] = k
        reduced.append((pivot, [x * k for x in v], mix))
        free.append(r)
    readout = []
    for r, used in expression.items():
        row = [Fraction(0)] * count
        row[r] = Fraction(1)
        for q, z in used.items():
            row[q] = -z
        ints = primitive(row)
        readout.append(ints if ints[r] > 0 else [-x for x in ints])
    return readout, free, list(expression)


def path_host(name: str, anchors: list, rows: list, last: int) -> dict:
    """Host with the free rows first, so its readout is [B | positive diagonal]."""
    _, free, dependent = annihilator_readout(anchors, rows, last)
    rows = [rows[r] for r in free + dependent]
    readout, free, dependent = annihilator_readout(anchors, rows, last)
    check(free == list(range(len(free))), "free rows must come first")
    return {"name": name, "anchors": anchors, "N": last, "W": [w for w, _ in rows], "D": [e for _, e in rows],
            "C": readout, "free_rows": len(free)}


# ------------------------------------------------------- exact dictionary simplex
#
# A tableau keeps every form as den * f = sum(row[j] * f[nb[j]]) + row[-1]. All forms are meant
# to be nonnegative. Only integers appear in the rows.


def reduce_row(den: int, row: list) -> tuple:
    g = den
    for v in row:
        if v:
            g = gcd(g, v)
        if g == 1:
            return den, row
    return den // g, [v // g for v in row]


def tableau(count: int, forms: list) -> dict:
    """Gauss-Jordan on the first independent forms, which become the nonbasic ones."""
    solved: list = []
    chosen: list = []
    for i, form in enumerate(forms):
        v = [Fraction(x) for x in form[:count]]
        mix = {i: Fraction(1)}
        for p, w, c in solved:
            k = v[p]
            if k:
                v = [a - k * b for a, b in zip(v, w)]
                for q, z in c.items():
                    mix[q] = mix.get(q, Fraction(0)) - k * z
        p = next((j for j in range(count) if v[j]), None)
        if p is None:
            continue
        k = inverse(v[p])
        v = [a * k for a in v]
        mix = {q: z * k for q, z in mix.items()}
        updated = []
        for p2, w, c in solved:
            k = w[p]
            if k:
                w = [a - k * b for a, b in zip(w, v)]
                c = dict(c)
                for q, z in mix.items():
                    c[q] = c.get(q, Fraction(0)) - k * z
            updated.append((p2, w, c))
        solved = updated + [(p, v, mix)]
        chosen.append(i)
        if len(solved) == count:
            break
    check(len(solved) == count, "forms do not determine the unknowns")
    inv: dict = {}
    for p, _, c in solved:
        row = [c.get(q, Fraction(0)) for q in chosen]
        inv[p] = row + [-sum(c.get(q, Fraction(0)) * forms[q][count] for q in chosen)]
    tab = {"count": count, "nb": list(chosen), "start": list(chosen), "inv": inv, "rows": {}, "forms": list(forms)}
    for i in range(len(forms)):
        if i not in chosen:
            add_row(tab, i)
    return tab


def clone(tab: dict) -> dict:
    out = dict(tab)
    out["nb"] = list(tab["nb"])
    out["rows"] = dict(tab["rows"])
    out["forms"] = list(tab["forms"])
    return out


def add_row(tab: dict, i: int) -> None:
    count, form = tab["count"], tab["forms"][i]
    acc = [Fraction(0)] * count + [Fraction(form[count])]
    for p in range(count):
        if form[p]:
            acc = [a + form[p] * b for a, b in zip(acc, tab["inv"][p])]
    out = [Fraction(0)] * count + [acc[count]]
    where = {q: j for j, q in enumerate(tab["nb"])}
    for j, q in enumerate(tab["start"]):
        k = acc[j]
        if not k:
            continue
        if q in where:
            out[where[q]] += k
        else:
            den, row = tab["rows"][q]
            k = k * Fraction(1, den)
            out = [a + k * b for a, b in zip(out, row)]
    den = common_denominator(out)
    tab["rows"][i] = reduce_row(den, [int(a * den) for a in out])


def push(tab: dict, form: list) -> int:
    tab["forms"].append(form)
    add_row(tab, len(tab["forms"]) - 1)
    return len(tab["forms"]) - 1


def drop_last(tab: dict) -> tuple:
    i = len(tab["forms"]) - 1
    tab["forms"].pop()
    return tab["rows"].pop(i)


def pivot_on(tab: dict, i: int, j: int) -> None:
    den, row = tab["rows"].pop(i)
    enter = tab["nb"][j]
    if row[j] > 0:
        nd, nr = row[j], [-v for v in row]
        nr[j] = den
    else:
        nd, nr = -row[j], list(row)
        nr[j] = -den
    nd, nr = reduce_row(nd, nr)
    tab["nb"][j] = i
    for k in list(tab["rows"]):
        d2, r2 = tab["rows"][k]
        c = r2[j]
        if c:
            mixed = [nd * x + c * y for x, y in zip(r2, nr)]
            mixed[j] = c * nr[j]
            tab["rows"][k] = reduce_row(d2 * nd, mixed)
    tab["rows"][enter] = (nd, nr)


def make_feasible(tab: dict) -> Any:
    """None when all forms can be nonnegative, else multipliers whose sum is a negative constant."""
    count = tab["count"]
    while True:
        bad = [i for i in tab["rows"] if tab["rows"][i][1][count] < 0]
        if not bad:
            return None
        i = min(bad)
        den, row = tab["rows"][i]
        options = [(tab["nb"][j], j) for j in range(count) if row[j] > 0]
        if not options:
            proof = {i: den}
            for j in range(count):
                if row[j]:
                    proof[tab["nb"][j]] = -row[j]
            return proof
        pivot_on(tab, i, min(options)[1])


def minimum(tab: dict, form: list) -> Any:
    """Least value of a form with its multipliers, or None when it is unbounded below."""
    count = tab["count"]
    i = push(tab, form)
    while True:
        den, row = tab["rows"][i]
        options = [(tab["nb"][j], j) for j in range(count) if row[j] < 0]
        if not options:
            drop_last(tab)
            return Fraction(row[count], den), {tab["nb"][j]: Fraction(row[j], den) for j in range(count) if row[j]}
        j = min(options)[1]
        best = None
        for k, (_, r2) in tab["rows"].items():
            if k != i and r2[j] < 0:
                key = (Fraction(r2[count], -r2[j]), k)
                if best is None or key < best:
                    best = key
        if best is None:
            drop_last(tab)
            return None
        pivot_on(tab, best[1], j)


def violated(tab: dict, form: list) -> bool:
    push(tab, form)
    return drop_last(tab)[1][tab["count"]] < 0


# ------------------------------------------------------------- exclusion trees


def circuits(anchors: list) -> list:
    """Integer vectors of the minimal linear relations between anchors, with both signs."""
    size, d = len(anchors), len(anchors[0])
    out = set()
    for k in range(2, d + 2):
        for subset in itertools.combinations(range(size), k):
            rows = [[Fraction(anchors[s][i]) for s in subset] for i in range(d)]
            pivots: list = []
            r = 0
            for c in range(k):
                p = next((i for i in range(r, d) if rows[i][c]), None)
                if p is None:
                    continue
                rows[r], rows[p] = rows[p], rows[r]
                q = inverse(rows[r][c])
                rows[r] = [v * q for v in rows[r]]
                for i in range(d):
                    if i != r and rows[i][c]:
                        f = rows[i][c]
                        rows[i] = [x - f * y for x, y in zip(rows[i], rows[r])]
                pivots.append(c)
                r += 1
            loose = [c for c in range(k) if c not in pivots]
            if len(loose) != 1:
                continue
            v = [Fraction(0)] * k
            v[loose[0]] = Fraction(1)
            for i, c in enumerate(pivots):
                v[c] = -rows[i][loose[0]]
            if any(x == 0 for x in v):
                continue
            full = [0] * size
            for s, x in zip(subset, primitive(v)):
                full[s] = x
            out.add(tuple(full))
            out.add(tuple(-x for x in full))
    return sorted(out, reverse=True)


def exclusion_certificate(host: dict) -> dict:
    """Search all sign choices of the activations. Every branch ends in an exact proof."""
    anchors, last, readout, k = host["anchors"], host["N"], host["C"], host["free_rows"]
    rows = list(zip(host["W"], host["D"]))
    size, count = len(anchors), len(rows)
    levels = [path_activations(anchors, rows, t) for t in range(last + 1)]
    unknowns = k * size
    relations = circuits(anchors)

    def unit(a: int, sign: int) -> tuple:
        return tuple(sign if a == b else 0 for b in range(size))

    def activation(r: int, a: int) -> list:
        form = [0] * (unknowns + 1)
        if r < k:
            form[r * size + a] = 1
        else:
            c = readout[r - k]
            for s in range(k):
                form[s * size + a] = -c[s]
            form[unknowns] = sum(c[s] * levels[0][s][a] for s in range(count))
        return form

    table = [[activation(r, a) for a in range(size)] for r in range(count)]

    def weighted(r: int, w: tuple) -> tuple:
        form = [sum(w[a] * table[r][a][j] for a in range(size)) for j in range(unknowns + 1)]
        g = 0
        for v in form:
            g = gcd(g, v)
        return ([v // g for v in form], g) if g else (form, 1)

    base = []
    source = []
    for r in range(count):
        for w in [unit(a, 1) for a in range(size)] + [w for w in relations if sum(1 for x in w if x < 0) == 1]:
            form, g = weighted(r, w)
            base.append(form)
            source.append((r, w, g))
    choices = []
    for r in range(count):
        for w in relations:
            negative = [a for a in range(size) if w[a] < 0]
            if len(negative) >= 2:
                options = [unit(a, -1) for a in negative] + ([w] if any(x > 0 for x in w) else [])
                scaled = [weighted(r, x) for x in options]
                choices.append((r, w, negative, [f for f, _ in scaled],
                                [(r, x, g) for x, (_, g) in zip(options, scaled)]))
    tag = next(
        (r, a) for r in range(k) for a in range(size)
        if levels[0][r][a] > 0 and levels[1][r][a] > levels[0][r][a]
        and all(levels[t + 1][r][a] - levels[t][r][a] == levels[1][r][a] - levels[0][r][a] for t in range(last))
    )

    def pinned(tab: dict, i: int) -> Any:
        """The common value of unknown i, with both proofs, or None when it still varies."""
        up = [1 if j == i else 0 for j in range(unknowns + 1)]
        low = minimum(tab, up)
        if low is None:
            return None
        high = minimum(tab, [-v for v in up])
        if high is None or low[0] + high[0] != 0:
            return None
        return low[0], [low[1], high[1]]

    def solved(tab: dict) -> Any:
        found = pinned(tab, tag[0] * size + tag[1])
        if found is None:
            return None
        steps = [t for t in range(last + 1) if levels[t][tag[0]][tag[1]] == found[0]]
        check(len(steps) == 1, "a safe edit has an unexpected tag")
        if steps[0] > 0:
            return steps[0], found[1]
        proofs: list = []
        for i in range(unknowns):
            found = pinned(tab, i)
            if found is None:
                return None
            check(found[0] == levels[0][i // size][divmod(i, size)[1]], "an extra safe edit exists")
            proofs += found[1]
        return 0, proofs

    weights = [list(w) for w in relations]

    def weight_index(w: tuple) -> int:
        if list(w) not in weights:
            weights.append(list(w))
        return weights.index(list(w))

    def facts(proof: dict, trail: list) -> tuple:
        scaled = {i: Fraction(m) * Fraction(1, trail[i][2]) for i, m in proof.items() if m}
        den = common_denominator(scaled.values())
        out = [[int(v * den), trail[i][0], weight_index(trail[i][1])] for i, v in scaled.items()]
        check(all(f[0] > 0 for f in out), "multipliers must be positive")
        return den, out

    def search(tab: dict, left: list, trail: list) -> list:
        waiting = [c for c in left if all(violated(tab, f) for f in choices[c][3])]
        if not waiting:
            done = solved(clone(tab))
            if done is not None:
                return ["solved", done[0], [list(facts(p, trail)) for p in done[1]]]
            waiting = left
        best = None
        for c in waiting:
            children = []
            for form in choices[c][3]:
                child = clone(tab)
                push(child, form)
                children.append((child, make_feasible(child)))
            alive = sum(1 for _, proof in children if proof is None)
            if best is None or alive < best[0]:
                best = (alive, c, children)
            if alive <= 1:
                break
        check(best is not None, "the search is stuck")
        _, c, children = best
        r, w, negative, _, tags = choices[c]
        rest = [x for x in left if x != c]
        parts = []
        for (child, proof), item in zip(children, tags):
            path = trail + [item]
            if proof is None:
                parts.append(search(child, rest, path))
            else:
                _, used = facts(proof, path)
                g = 0
                for f in used:
                    g = gcd(g, f[0])
                parts.append(["dead", [[f[0] // g, f[1], f[2]] for f in used]])
        tail = parts[len(negative)] if len(parts) > len(negative) else ["clash", r, weight_index(w)]
        for i in reversed(range(len(negative))):
            tail = ["split", r, negative[i], parts[i], tail]
        return tail

    start = tableau(unknowns, base)
    check(make_feasible(start) is None, "the base activations must be feasible")
    tree = search(start, list(range(len(choices))), source)
    return {"weights": weights, "tag": list(tag), "tree": tree}


def certified_hosts() -> dict:
    line = [[0, 1], [1, 1], [2, 1]]
    half = [[1, 0], [-1, 0], [0, 1], [1, 1]]
    triple = [([b - a, 2 * a], [d - c, 2 * c]) for a, b, c, d in TRIPLE_ENDPOINTS]
    hosts = [
        path_host("biased_line_0_1_2_h3", line, triple, 2),
        path_host("half_plane_h2", half, path_rows(HALF_TWO, (1, 0)), 1),
        path_host("half_plane_h3", half, path_rows(HALF_THREE, (1, 0)), 2),
        path_host("positive_triangle_h2", [[1, 0], [0, 1], [-1, -1]], path_rows(TRIANGLE, (1, 2)), 1),
        path_host("biased_square_h2", [[0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]],
                  path_rows(SQUARE, (2, 8, 1)), 1),
        path_host("biased_interior_point_h2", [[0, 0, 1], [3, 0, 1], [0, 3, 1], [1, 1, 1]],
                  path_rows(INTERIOR, (1, 3, 1)), 1),
    ]
    for host in hosts:
        host.update(exclusion_certificate(host))
    return {"schema": "d1.certified_hosts.v1", "hosts": hosts}


# ------------------------------------------------------- antipodal hosts, h = 1..12


def antipodal_host(last: int) -> dict:
    """Weights 2, 1, 0, ... and their negatives, with a sparse readout."""
    pairs = 2 * last + 5
    weights = [2 - j for j in range(pairs)] + [j - 2 for j in range(pairs)]
    steps = [2] * pairs + [-2] * pairs
    readout = [[[j, 1], [pairs + j, -1], [2, -1], [pairs + 2, 1]] for j in range(pairs) if j != 2]
    readout += [[[2 * s, 1], [2 * s + 1, -2], [2 * s + 2, 1]] for s in range(last + 2)]
    readout.append([[1, 1], [pairs + 2 * last + 3, 1]])
    return {"N": last, "W": weights, "D": steps, "C": readout}


def antipodal_hosts() -> dict:
    return {"schema": "d1.antipodal_hosts.v1", "hosts": [antipodal_host(last) for last in range(12)]}


# ------------------------------------------------------------- one nonzero anchor


def kernel_basis(readout: tuple, n: int) -> list:
    rows = [[Fraction(x) for x in row] for row in readout]
    pivots: list = []
    r = 0
    for c in range(n):
        p = next((i for i in range(r, len(rows)) if rows[i][c]), None)
        if p is None:
            continue
        rows[r], rows[p] = rows[p], rows[r]
        q = inverse(rows[r][c])
        rows[r] = [v * q for v in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][c]:
                f = rows[i][c]
                rows[i] = [x - f * y for x, y in zip(rows[i], rows[r])]
        pivots.append(c)
        r += 1
    out = []
    for loose in range(n):
        if loose not in pivots:
            v = [Fraction(0)] * n
            v[loose] = Fraction(1)
            for i, c in enumerate(pivots):
                v[c] = -rows[i][loose]
            out.append(primitive(v))
    return out


def cone_generators(readout: tuple, z: tuple) -> list:
    """Generators of {y : C y = 0, y >= 0 where z = 0}. The kernel has dimension at most two."""
    n = len(z)
    basis = kernel_basis(readout, n)
    check(len(basis) <= 2, "kernel dimension above two")
    lines = [list(v) for v in basis]
    if len(basis) == 2:
        for i in range(n):
            v = [basis[1][i] * x - basis[0][i] * y for x, y in zip(basis[0], basis[1])]
            if any(v):
                lines.append(primitive(v))
    out = []
    for v in lines:
        for y in (v, [-x for x in v]):
            if y not in out and all(y[i] >= 0 for i in range(n) if z[i] == 0):
                out.append(y)
    return out


def image(readout: tuple, v: Any) -> list:
    return [dot(row, v) for row in readout]


def scaled_family(z: tuple, family: list) -> dict:
    """Write a rational family as integer edits of the host scaled by q."""
    q = common_denominator([x for e in family for x in e])
    return {"q": q, "edits": [[int(Fraction(x) * q) for x in e] for e in family]}


def balanced_family(z: tuple, rho: list, support: list, p: int) -> list:
    """p-1 copies of a silent direction and one edit that wakes a row on the last step."""
    j = support[0]
    last = [Fraction(0)] * len(z)
    for i in support:
        last[i] = Fraction(-p * rho[i] - z[i])
    last[j] = Fraction(-(2 * p - 3) * rho[j], 2) - z[j]
    return [[Fraction(x) for x in rho]] * (p - 1) + [last]


def failing_family(z: tuple, readout: tuple, p: int) -> Any:
    """A family of p edits in which only the full sum changes an output, or None."""
    n = len(z)
    for j in range(n):
        if z[j] < 0:
            return [[Fraction(-z[j], p - 1) if i == j else Fraction(0) for i in range(n)]] * p
    zero = [i for i in range(n) if z[i] == 0]
    for y in cone_generators(readout, z):
        if any(y) and min(y) >= 0 and all(i in zero for i in range(n) if y[i]):
            return balanced_family(z, y, [i for i in range(n) if y[i]], p)
        falling = [i for i in range(n) if y[i] < 0 and z[i] > 0]
        if falling:
            times = sorted({Fraction(z[i], -y[i]) for i in falling})
            first = times[0]
            cap = Fraction(p, p - 1) * first
            if len(times) > 1:
                cap = min(cap, times[1])
            total = (first + cap) * Fraction(1, 2)
            excess = [(total - first) * -y[i] if i in falling and Fraction(z[i], -y[i]) == first else 0
                      for i in range(n)]
            if any(image(readout, excess)):
                return [[total * Fraction(x, p) for x in y]] * p
            support = [i for i in range(n) if excess[i]]
            return balanced_family(z, [z[i] if i in support else 0 for i in range(n)], support, p)
    return None


def failing_pair(z: tuple, readout: tuple) -> Any:
    """Two safe edits with an unsafe sum when the feasible cone is not trivial."""
    n = len(z)
    for y in cone_generators(readout, z):
        lifted = [i for i in range(n) if z[i] == 0 and y[i] > 0]
        if lifted:
            j = lifted[0]
            return [y, [-y[j] if i == j else 0 for i in range(n)]]
    return None


def single_anchor_cases() -> list:
    signs = (-2, -1, 1, 2)
    levels = (-1, 0, 1, 2)
    out = [(z, ((1,),)) for z in itertools.product(levels, repeat=1)]
    out += [(z, (c,)) for c in itertools.product(signs, repeat=2) if c[0] > 0
            for z in itertools.product(levels, repeat=2)]
    out += [(z, (c,)) for c in itertools.product(signs, repeat=3) if c[0] > 0
            for z in itertools.product(levels[1:], repeat=3)]
    out += [(z, ((1, 0, a), (0, 1, b))) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b
            for z in itertools.product(levels[1:], repeat=3)]
    return out


def single_anchor_record(z: tuple, readout: tuple) -> dict:
    families = []
    for p in (2, 3, 4):
        family = failing_family(z, readout, p)
        if family is not None:
            families.append(scaled_family(z, family))
    if families:
        return {"z": list(z), "C": [list(r) for r in readout], "index": "inf", "families": families}
    pair = failing_pair(z, readout)
    if pair is not None:
        return {"z": list(z), "C": [list(r) for r in readout], "index": 2, "families": [scaled_family(z, pair)]}
    return {"z": list(z), "C": [list(r) for r in readout], "index": 1, "families": []}


def single_anchor_hosts() -> dict:
    return {"schema": "d1.single_anchor_hosts.v1",
            "hosts": [single_anchor_record(z, c) for z, c in single_anchor_cases()]}


# --------------------------------------------------------- two independent anchors


def two_anchor_hosts() -> dict:
    """Biased anchors 0 and 1 on the line. Preactivations are prescribed anchor by anchor."""
    order = {1: 1, 2: 2, "inf": 3}
    records = []
    for readout in (((1, 1),), ((1, -1),), ((1, -2),), ((1, 0), (0, 1))):
        for first in itertools.product((-1, 0, 1), repeat=2):
            for second in itertools.product((-1, 0, 1), repeat=2):
                cases = [single_anchor_record(z, readout) for z in (first, second)]
                spot = 0 if order[cases[0]["index"]] >= order[cases[1]["index"]] else 1
                lifted = []
                for family in cases[spot]["families"]:
                    # (-1, 1) is 1 at the point 0 and 0 at the point 1. (1, 0) is the other way round.
                    dual = ((-1, 1), (1, 0))[spot]
                    lifted.append({"q": family["q"], "edits": [[[x * v for v in dual] for x in e]
                                                               for e in family["edits"]]})
                records.append({
                    "W": [[b - a, a] for a, b in zip(first, second)], "C": [list(r) for r in readout],
                    "single_indices": [c["index"] for c in cases], "index": cases[spot]["index"],
                    "families": lifted,
                })
    return {"schema": "d1.two_anchor_hosts.v1", "anchors": [[0, 1], [1, 1]], "hosts": records}


# ------------------------------------------------------ rank two, scope and routing


def velocity_records() -> dict:
    """Vertex velocities in a fixed plane whose copy counts cannot differ along a dependence."""
    out = []
    for last in range(1, 7):
        b = last + 2
        out.append({"name": f"square_N{last}", "N": last, "vertices": [[0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]],
                    "relation": [1, -1, -1, 1], "u": [0, 0, 1], "v": [b - 1, b * b - 1, 1]})
    for last in range(1, 5):
        b = last + 2
        out.append({"name": f"trapezoid_N{last}", "N": last,
                    "vertices": [[0, 0, 1], [2, 0, 1], [0, 1, 1], [1, 1, 1]],
                    "relation": [1, -1, -2, 2], "u": [0, 0, 1], "v": [b, b * b * b, 1]})
    return {"schema": "d1.rank_two_velocities.v1", "cases": out}


def joint_family(z: tuple, columns: tuple, p: int) -> dict:
    """Edits of both the preactivations and the readout. Only the full sum moves the output."""
    if z == (0, 0):
        s = Fraction(2, 2 * p - 3)
        u = columns[1]
        first = {"weights": [1, 2], "readout": [-2 * u - columns[0], 0]}
        rest = [{"weights": [-s, 0], "readout": [0, -s * u]}] * (p - 1)
        return {"p": p, "edits": [first] + rest}
    speed = Fraction(columns[0] - columns[1], z[0] + z[1])
    # The output stays fixed until the first row is switched off, at total time z[0].
    total = z[0] + Fraction(1, p)
    if columns[0] + total * speed == 0:
        total = z[0] + Fraction(1, p + 1)
    step = total * Fraction(1, p)
    return {"p": p, "edits": [{"weights": [-step, step], "readout": [step * speed, step * speed]}] * p}


def text(value: Any) -> str:
    f = Fraction(value)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def negative_controls() -> dict:
    joint = []
    for z, columns in (((1, 1), (3, 1)), ((2, 1), (1, 4)), ((1, 0), (1, 2)), ((0, 0), (2, 5))):
        for p in range(2, 7):
            family = joint_family(z, columns, p)
            joint.append({"z": list(z), "C": list(columns), "p": p, "edits": [
                {"weights": [text(x) for x in e["weights"]], "readout": [text(x) for x in e["readout"]]}
                for e in family["edits"]]})
    return {
        "schema": "d1.negative_controls.v1",
        "tolerance": [{"p": p, "base": p - 1, "step": 1, "tolerance": p - 1} for p in range(2, 13)],
        "joint_edits": joint,
        "non_spanning_positives": {
            "anchors": [[1, 0, 1], [2, 0, 1], [0, 1, 1], [0, -1, 1], [-1, 0, 1]],
            "weight": [1, 0, 0], "readout": 1, "positive_rank": 2, "ambient_rank": 3, "index": 1,
        },
        "non_unique_weights": {
            "anchors": [[1, 0], [0, 1], [-1, -1]], "scale": 4, "base": [-3, -3, 6], "other": [-4, -2, 6],
            "activations": [0, 0, 6],
        },
    }


def corridor_routing() -> dict:
    """Demands of two channels each on the six plastic channels 2..7 of eight."""
    cases = (
        ("disjoint", [[2, 3], [4, 5], [6, 7]], [[2, 3], [4, 5], [6, 7]], [[0, 1, 2], []]),
        ("saturated", [[2, 3], [2, 3], [2, 3]], [[2, 3], [], []], [[], [2, 3]]),
        ("partial", [[3, 4], [4, 5], [5, 6]], [[3, 4], [5], [6]], [[], [3, 4, 5, 6]]),
    )
    out = []
    for name, corridors, assignment, cover in cases:
        routed = sum(len(a) for a in assignment)
        out.append({"name": name, "channels": 8, "core_rows": 2, "demands": [2, 2, 2], "corridors": corridors,
                    "assignment": assignment, "cut_plasmids": cover[0], "cut_channels": cover[1],
                    "deficit": 6 - routed})
    return {"schema": "d1.corridor_routing.v1", "cases": out,
            "upstream": {"repository": "Moissanite-Labs/weft",
                         "commit": "df4f9fa45640d7ee840f4529025a9a556d98684c",
                         "file": "weft/runtime/plasm/synaptic_flow.py",
                         "function": "allocate_disjoint_synaptic_corridors"}}


# ------------------------------------------------------------------------- main


def encode(payload: Any) -> Any:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def build() -> dict:
    return {
        "d1_certified_hosts.json": encode(certified_hosts()),
        "d1_antipodal_hosts.json": encode(antipodal_hosts()),
        "d1_single_anchor_hosts.json": encode(single_anchor_hosts()),
        "d1_two_anchor_hosts.json": encode(two_anchor_hosts()),
        "d1_rank_two_velocities.json": encode(velocity_records()),
        "d1_negative_controls.json": encode(negative_controls()),
        "d1_corridor_routing.json": encode(corridor_routing()),
    }


def main(argv: list) -> int:
    """With no argument write into data/. With one argument write into that directory."""
    target = Path(argv[0]) if argv else Path(__file__).resolve().parent.parent.joinpath("data")
    if len(argv) > 1 or not target.is_dir():
        sys.stdout.write("usage: generate_d1_witnesses.py [existing directory]\n")
        return 1
    for name, raw in build().items():
        target.joinpath(name).write_bytes(raw)
        sys.stdout.write(f"{name} {len(raw)} {hashlib.sha256(raw).hexdigest()}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
