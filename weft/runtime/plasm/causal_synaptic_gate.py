"""Parent-gated synaptic routing, quorum transition check, 2-channel margin gate, and mid-rank normalization.

Every invariant and certificate check in this module is executed directly in Python
(no unverified external proofs are assumed). Routing delegates max-flow and min-cut
extraction to the shared iterative ``DinicSynapticFlowKernel`` in ``synaptic_flow.py``
and checks per-edge capacity, interior flow conservation, and s-t cut equality.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

from weft.runtime.plasm.synaptic_flow import DinicSynapticFlowKernel, compute_cut_capacity


def _require_int(value: object, name: str, *, lo: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if lo is not None and value < lo:
        raise ValueError(f"{name} must be >= {lo}, got {value}")
    return value


def _require_fraction(value: object, name: str) -> Fraction:
    if not isinstance(value, Fraction):
        raise ValueError(f"{name} must be a Fraction, got {value!r}")
    return value


@dataclass(frozen=True)
class CertifiedSynapticFlow:
    max_flow: int
    cut_capacity: int
    source_side_nodes: Tuple[int, ...]
    blocked_secondary_hops: int
    dropped_out_of_range_primary_hops: int
    dropped_broken_or_unknown_primary_hops: int
    dropped_out_of_range_secondary_hops: int
    dropped_broken_or_unknown_secondary_hops: int
    total_rejected_hops: int
    flow_conservation_verified: bool
    capacity_bounds_verified: bool
    primal_dual_verified: bool


def _verify_flow_and_cut(
    kernel: DinicSynapticFlowKernel,
    source: int,
    sink: int,
    flow: int,
    s_cut: Set[int],
) -> Tuple[bool, bool, int]:
    """Check capacity bounds, node flow conservation, and cut capacity over original edges."""
    in_flow = [0] * kernel.n
    out_flow = [0] * kernel.n
    cap_ok = True

    for u in range(kernel.n):
        for edge in kernel.adj[u]:
            if edge.cap > 0:
                if edge.flow < 0 or edge.flow > edge.cap:
                    cap_ok = False
                out_flow[u] += edge.flow
                in_flow[edge.to] += edge.flow

    cons_ok = (
        (out_flow[source] - in_flow[source] == flow)
        and (in_flow[sink] - out_flow[sink] == flow)
        and all(
            in_flow[v] == out_flow[v]
            for v in range(kernel.n)
            if v != source and v != sink
        )
    )
    cut_cap = compute_cut_capacity(kernel.original_edges, s_cut)
    return cap_ok, cons_ok, cut_cap


def route_causal_synaptic_flow(
    num_rungs: int,
    intact_receptors: Sequence[Tuple[int, bool]],
    primary_matches: Sequence[Tuple[int, int]],
    secondary_hops: Sequence[Tuple[int, int]],
    conserved_parent_rungs: Iterable[int],
) -> CertifiedSynapticFlow:
    """Route unit-capacity primary and parent-gated secondary hops via shared iterative Dinic.

    Receptor identifiers may be any unique integers (0-based, 1-based, or sparse); they are
    mapped to dense internal graph nodes so no receptor identifier can alias source or sink.
    Duplicate receptor identifiers raise ``ValueError``.

    Both primary matches and secondary hops are checked against ``1 <= rung_k <= num_rungs``,
    and every rejected hop is counted by reason.
    """
    num_rungs = _require_int(num_rungs, "num_rungs", lo=0)

    receptor_to_node: Dict[int, int] = {}
    intact_ids: Set[int] = set()
    num_left = len(primary_matches) + len(secondary_hops)
    for idx, (rid, is_intact) in enumerate(intact_receptors):
        rid_i = _require_int(rid, "receptor_id")
        if not isinstance(is_intact, bool):
            raise ValueError(f"receptor intact flag for {rid_i} must be a bool, got {is_intact!r}")
        if rid_i in receptor_to_node:
            raise ValueError(f"Duplicate receptor id {rid_i}")
        receptor_to_node[rid_i] = 1 + num_left + idx
        if is_intact:
            intact_ids.add(rid_i)

    conserved_set: Set[int] = {_require_int(r, "conserved_parent_rung") for r in conserved_parent_rungs}

    source = 0
    sink = 1 + num_left + len(receptor_to_node)
    kernel = DinicSynapticFlowKernel(sink + 1)

    for i in range(num_left):
        kernel.add_edge(source, 1 + i, 1)
    for rid_i in intact_ids:
        kernel.add_edge(receptor_to_node[rid_i], sink, 1)

    dropped_oor_primary = 0
    dropped_bad_rec_primary = 0
    for i, (rung_k, rid) in enumerate(primary_matches):
        rung_i = _require_int(rung_k, "primary rung")
        rid_i = _require_int(rid, "primary receptor_id")
        if not (1 <= rung_i <= num_rungs):
            dropped_oor_primary += 1
            continue
        if rid_i not in intact_ids:
            dropped_bad_rec_primary += 1
            continue
        kernel.add_edge(1 + i, receptor_to_node[rid_i], 1)

    blocked_secondary = 0
    dropped_oor_secondary = 0
    dropped_bad_rec_secondary = 0
    offset = len(primary_matches)
    for j, (rung_k, rid) in enumerate(secondary_hops):
        rung_i = _require_int(rung_k, "secondary rung")
        rid_i = _require_int(rid, "secondary receptor_id")
        if not (1 <= rung_i <= num_rungs):
            dropped_oor_secondary += 1
            continue
        if rung_i not in conserved_set:
            blocked_secondary += 1
            continue
        if rid_i not in intact_ids:
            dropped_bad_rec_secondary += 1
            continue
        kernel.add_edge(1 + offset + j, receptor_to_node[rid_i], 1)

    flow = kernel.solve_max_flow(source, sink)
    s_cut_tuple = kernel.extract_residual_min_cut(source, sink, mode="source_minimal")
    s_cut = set(s_cut_tuple)
    cap_ok, cons_ok, cut_cap = _verify_flow_and_cut(kernel, source, sink, flow, s_cut)
    total_rejected = (
        blocked_secondary
        + dropped_oor_primary
        + dropped_bad_rec_primary
        + dropped_oor_secondary
        + dropped_bad_rec_secondary
    )
    return CertifiedSynapticFlow(
        max_flow=flow,
        cut_capacity=cut_cap,
        source_side_nodes=s_cut_tuple,
        blocked_secondary_hops=blocked_secondary,
        dropped_out_of_range_primary_hops=dropped_oor_primary,
        dropped_broken_or_unknown_primary_hops=dropped_bad_rec_primary,
        dropped_out_of_range_secondary_hops=dropped_oor_secondary,
        dropped_broken_or_unknown_secondary_hops=dropped_bad_rec_secondary,
        total_rejected_hops=total_rejected,
        flow_conservation_verified=cons_ok,
        capacity_bounds_verified=cap_ok,
        primal_dual_verified=(
            cap_ok
            and cons_ok
            and flow == cut_cap
            and source in s_cut
            and sink not in s_cut
        ),
    )


def check_crushing_quorum_transition(
    locked_scaffolds: int,
    mobile_scaffolds: int,
    transient_workers: int,
    quorum_req: int,
    aura_drain: int,
) -> Dict[str, object]:
    """Check whether transient/mobile quorum drops below ``quorum_req`` after aura drain."""
    locked_scaffolds = _require_int(locked_scaffolds, "locked_scaffolds", lo=0)
    mobile_scaffolds = _require_int(mobile_scaffolds, "mobile_scaffolds", lo=0)
    transient_workers = _require_int(transient_workers, "transient_workers", lo=0)
    quorum_req = _require_int(quorum_req, "quorum_req", lo=0)
    aura_drain = _require_int(aura_drain, "aura_drain", lo=0)

    pre_quorum = (locked_scaffolds + mobile_scaffolds + transient_workers) >= quorum_req
    post_mobile = max(0, mobile_scaffolds - aura_drain)
    post_quorum = (locked_scaffolds + post_mobile) >= quorum_req
    return {
        "pre_transition_quorum": pre_quorum,
        "sticky_would_admit": pre_quorum,
        "turn_end_quorum_holds": pre_quorum and post_quorum,
        "crushed_by_gate_slam": pre_quorum and not post_quorum,
        "required_locked_floor": max(0, quorum_req - post_mobile),
    }


def single_channel_floating_drift_margin(
    p_seed: Fraction,
    r_drift_null: Fraction,
    r_drift_mitosis: Fraction,
    c_mitosis: Fraction,
) -> Fraction:
    """Half-gap ``|q(r_null, 0) - q(r_mitosis, c)| / 2`` on the single scalar channel ``q``."""
    p_seed = _require_fraction(p_seed, "p_seed")
    r_drift_null = _require_fraction(r_drift_null, "r_drift_null")
    r_drift_mitosis = _require_fraction(r_drift_mitosis, "r_drift_mitosis")
    c_mitosis = _require_fraction(c_mitosis, "c_mitosis")
    if not (Fraction(0, 1) <= p_seed <= Fraction(1, 1)):
        raise ValueError("p_seed must lie in [0, 1]")
    if r_drift_null <= 0 or r_drift_mitosis <= 0:
        raise ValueError("drift ratios must be strictly positive")
    if c_mitosis < 0:
        raise ValueError("c_mitosis must be non-negative")

    q_null = (r_drift_null * p_seed) / (r_drift_null * p_seed + (1 - p_seed))
    q_mit = (r_drift_mitosis * p_seed + c_mitosis * (1 - p_seed)) / (
        r_drift_mitosis * p_seed + (1 - p_seed)
    )
    return abs(q_null - q_mit) / 2


def certify_two_channel_mitosis_farkas(
    p_seed: Fraction,
    r_drift: Fraction,
    c_mitosis: Fraction,
    noise_ceiling: Fraction = Fraction(1, 60),
) -> Dict[str, object]:
    """Compute exact 2-channel observables and a verifiable separating-hyperplane certificate.

    The null observable (``c = 0``) is ``v0 = (q_0, 0)`` and the mitosis observable is
    ``v1 = (q_1, u)`` where ``u = c * (1 - p) / (r * p + 1 - p)`` and ``eps_star = u / 2``.
    Note that ``eps_star`` depends on ``r_drift`` (monotonically non-increasing in ``r_drift``
    for ``p > 0``): for ``p = 1/20, c = 1/4``, ``eps_star`` is ``19/160`` at ``r = 1``,
    ``19/240`` at ``r = 11``, and ``1/16`` at ``r = 19``.

    The separating linear functional ``w = (0, 1)`` (with ``||w||_1 = 1``) separates the
    ``l_inf`` balls ``B_inf(v0, eps)`` and ``B_inf(v1, eps)`` cleanly at threshold
    ``t = u / 2`` independently of any null-state drift ``r_0`` on the ``q`` axis, and
    the returned certificate is checkable via ``verify_two_channel_mitosis_certificate``.
    """
    p_seed = _require_fraction(p_seed, "p_seed")
    r_drift = _require_fraction(r_drift, "r_drift")
    c_mitosis = _require_fraction(c_mitosis, "c_mitosis")
    noise_ceiling = _require_fraction(noise_ceiling, "noise_ceiling")

    if not (Fraction(0, 1) <= p_seed < Fraction(1, 1)):
        raise ValueError("p_seed must lie in [0, 1)")
    if r_drift <= 0:
        raise ValueError("r_drift must be strictly positive")
    if c_mitosis < 0:
        raise ValueError("c_mitosis must be non-negative")
    if noise_ceiling < 0:
        raise ValueError("noise_ceiling must be non-negative")

    denom = r_drift * p_seed + (1 - p_seed)
    q_null = (r_drift * p_seed) / denom
    q_val = (r_drift * p_seed + c_mitosis * (1 - p_seed)) / denom
    u_val = (c_mitosis * (1 - p_seed)) / denom
    eps_star = u_val / 2
    certified = eps_star > noise_ceiling
    dual_normal = (Fraction(0, 1), Fraction(1, 1)) if certified else None
    threshold = u_val / 2 if certified else None
    slack = eps_star - noise_ceiling

    return {
        "v0_null": (q_null, Fraction(0, 1)),
        "v1_mitosis": (q_val, u_val),
        "q_channel": q_val,
        "u_channel": u_val,
        "eps_star": eps_star,
        "noise_ceiling": noise_ceiling,
        "slack_above_ceiling": slack,
        "certified_above_ceiling": certified,
        "farkas_dual_witness": (
            {
                "dual_normal": dual_normal,
                "l1_norm": Fraction(1, 1),
                "separating_threshold": threshold,
                "certified_l_inf_margin": eps_star,
                "slack_above_ceiling": slack,
            }
            if certified
            else None
        ),
    }


def verify_two_channel_mitosis_certificate(
    cert: Mapping[str, object],
    p_seed: Fraction,
    r_drift: Fraction,
    c_mitosis: Fraction,
    noise_ceiling: Fraction = Fraction(1, 60),
) -> bool:
    """Verify a certificate produced by ``certify_two_channel_mitosis_farkas``."""
    try:
        p_seed = _require_fraction(p_seed, "p_seed")
        r_drift = _require_fraction(r_drift, "r_drift")
        c_mitosis = _require_fraction(c_mitosis, "c_mitosis")
        noise_ceiling = _require_fraction(noise_ceiling, "noise_ceiling")
        if not (Fraction(0, 1) <= p_seed < Fraction(1, 1)) or r_drift <= 0 or c_mitosis < 0 or noise_ceiling < 0:
            return False
    except ValueError:
        return False

    denom = r_drift * p_seed + (1 - p_seed)
    v0 = ((r_drift * p_seed) / denom, Fraction(0, 1))
    v1 = ((r_drift * p_seed + c_mitosis * (1 - p_seed)) / denom, (c_mitosis * (1 - p_seed)) / denom)
    expected_eps = v1[1] / 2

    if cert.get("v0_null") != v0 or cert.get("v1_mitosis") != v1:
        return False
    if cert.get("eps_star") != expected_eps or cert.get("noise_ceiling") != noise_ceiling:
        return False

    claimed = cert.get("certified_above_ceiling")
    witness = cert.get("farkas_dual_witness")
    if not isinstance(claimed, bool):
        return False
    if not claimed:
        return witness is None and expected_eps <= noise_ceiling

    if not isinstance(witness, Mapping):
        return False
    normal = witness.get("dual_normal")
    threshold = witness.get("separating_threshold")
    margin = witness.get("certified_l_inf_margin")
    if (
        not isinstance(normal, tuple)
        or len(normal) != 2
        or not isinstance(normal[0], Fraction)
        or not isinstance(normal[1], Fraction)
        or not isinstance(threshold, Fraction)
        or not isinstance(margin, Fraction)
    ):
        return False
    w_q, w_u = normal
    l1 = abs(w_q) + abs(w_u)
    if l1 <= 0 or witness.get("l1_norm") != l1:
        return False
    # Separating hyperplane must hold regardless of floating drift q_0 in [0, 1]:
    # require w_q == 0 so separation does not rely on knowing r_0, and verify
    # l_inf ball separation around v0 and v1 strictly above noise_ceiling.
    if w_q != 0:
        return False
    s0 = w_q * v0[0] + w_u * v0[1]
    s1 = w_q * v1[0] + w_u * v1[1]
    if not (s0 + margin * l1 <= threshold <= s1 - margin * l1):
        return False
    if margin <= noise_ceiling or margin != expected_eps:
        return False
    return witness.get("slack_above_ceiling") == margin - noise_ceiling


def certify_two_channel_margin_over_drift_range(
    p_seed: Fraction,
    r_min: Fraction,
    r_max: Fraction,
    c_mitosis: Fraction,
    noise_ceiling: Fraction = Fraction(1, 60),
) -> Dict[str, object]:
    """Certify the worst-case 2-channel margin across ``r_drift in [r_min, r_max]``.

    Since ``u(r) = c(1-p) / (r*p + 1 - p)`` is non-increasing in ``r > 0`` for ``p >= 0``,
    the minimum margin over ``[r_min, r_max]`` is attained at ``r_max``.
    """
    r_min = _require_fraction(r_min, "r_min")
    r_max = _require_fraction(r_max, "r_max")
    if r_min <= 0 or r_max < r_min:
        raise ValueError("require 0 < r_min <= r_max")
    worst = certify_two_channel_mitosis_farkas(p_seed, r_max, c_mitosis, noise_ceiling=noise_ceiling)
    best = certify_two_channel_mitosis_farkas(p_seed, r_min, c_mitosis, noise_ceiling=noise_ceiling)
    return {
        "r_min": r_min,
        "r_max": r_max,
        "min_eps_star": worst["eps_star"],
        "max_eps_star": best["eps_star"],
        "certified_for_all_r_in_range": worst["certified_above_ceiling"],
        "worst_case_certificate": worst,
    }


def normalize_shard_midranks(shard_scores: Mapping[str, Sequence[float]]) -> Dict[str, List[float]]:
    """Rank-based mid-percentile normalization in (0, 1), invariant to strictly increasing transforms.

    Rejects non-numeric or non-finite (``NaN``, ``±Inf``) scores with ``ValueError`` so
    ranking cannot depend on input order.
    """
    out: Dict[str, List[float]] = {}
    for shard_id, scores in shard_scores.items():
        validated: List[float] = []
        for idx, raw in enumerate(scores):
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError(f"shard {shard_id!r}[{idx}]: expected finite number, got {raw!r}")
            val = float(raw)
            if not math.isfinite(val):
                raise ValueError(f"shard {shard_id!r}[{idx}]: non-finite score {raw!r}")
            validated.append(val)
        n = len(validated)
        if n == 0:
            out[shard_id] = []
            continue
        indexed = sorted(enumerate(validated), key=lambda x: x[1])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            mid_pct = (((i + 1 + j + 1) / 2.0) - 0.5) / n
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = mid_pct
            i = j + 1
        out[shard_id] = ranks
    return out
