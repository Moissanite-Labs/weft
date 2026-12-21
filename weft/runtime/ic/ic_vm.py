#!/usr/bin/env python3
"""
Weft Flat-Array Interaction Combinator VM (Codebase C3 — Interface I5)
======================================================================

Storage (version 2, port-indexed)
---------------------------------
Each node has three port slots. A wire joins two *ports*, not two nodes, so
for every port the VM stores both the peer node (`ports[n, i]`) and which port
of that node the wire reaches (`peer_ports[n, i]`). An open port, a free wire
end on the boundary of the net, is `-1` in both arrays. Version 1 stored only
the peer node. Two different nets could then share one representation (#52),
and rules mis-wired loops through the active pair (#66). Paper 2 studied the
version 1 reducer; that copy is frozen under papers/02-checkable-computation/.

Arity (ports beyond it must stay open): ERA 0, CON 2, DUP 2, SUP 2, VLV 1, FRC 1.

Rules
-----
`interact(a, b)` accepts only an **active pair**: two distinct live nodes whose
principal ports (port 0) are wired to each other. Anything else raises
`ValueError` before the net, allocator or trace change.

1. Pure Lafont interaction combinators (`ERA = 0`, `CON = 1`, `DUP = 2`):
   - Same kind and label (`CON-CON`, `DUP(L)-DUP(L)`) annihilate, joining aux
     port i of one node to aux port i of the other.
   - Different kinds or labels (`CON-DUP`, `DUP(L)-DUP(M)`) commute: two copies
     of each node cross over.
   - `ERA-ERA` vanishes; `ERA` against a binary node leaves two `ERA` nodes on
     its aux wires.
   - Every rule removes the pair's ports and contracts the paths through them,
     so a wire that loops back into the pair is rewired correctly.
   - Confluence of this implementation has not been established by its tests.
2. Weft extensions (`VLV = 3`, `FRC = 4`, `SUP = 5`):
   - `VLV` (metabolic valve) gates the reduction with the C2 tension bound and a
     positive budget. When it passes, `VLV` vanishes and its peer takes the
     valve's output wire (port 1). When it fails, `VLV` becomes `FRC` with its
     principal port open, and a new `ERA` is wired to the peer's principal
     port, forming an active pair that erases the peer.
   - `SUP(L)` annihilates with `SUP(L)` or `DUP(L)` and commutes otherwise.
   - `FRC` has no rule.

Allocation always takes the lowest free slot, so where new nodes go depends
only on the current graph. A BCP snapshot therefore fixes every later step,
and a record replays from its initial graph (see `replay_execution`).

Execution record
----------------
The initial graph is snapshotted at the first reduction (or by an explicit
`snapshot_initial_graph()`). From then on the graph is sealed: the only way to
change it is `interact`, so every change appears in the step log.
`trace_commitment_sha256` hashes
`initial_graph_bcp || step_log_json || final_graph_bcp` with domain separators.
It binds bytes and steps under SHA-256's collision resistance;
`verify_execution_record` replays the steps to check they follow the rules.
"""

from __future__ import annotations

import hashlib
import json
import math
import numbers
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from weft.runtime.invariants import TENSION_MAX, verify_tension_bound
from .bcp_codec import BCP_VERSION, NODE_ARITY, deserialize_graph_bcp, serialize_graph_bcp, validate_port_graph

Port = Tuple[int, int]


def _checked_int(value: Any, name: str) -> int:
    """Return `value` as an int, rejecting bool and non-integer types.

    Node, port, tag, and label arguments name a place in the net. Coercing
    True, 0.9, or "1" with int() would act on node 1 or 0 instead of
    failing, so only integer types pass. NumPy integers count.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    return int(value)

def _checked_valve_inputs(tension: Any, metabolic_budget: Any) -> Tuple[float, float]:
    """Return (tension, metabolic_budget) as finite floats.

    Checked on every interact() call, not only for a VLV pair, so a bad
    value fails before any reduction instead of after earlier pairs in a
    normalize() run have already changed the net (#384).
    """
    if (
        isinstance(tension, bool)
        or not isinstance(tension, numbers.Real)
        or isinstance(metabolic_budget, bool)
        or not isinstance(metabolic_budget, numbers.Real)
    ):
        raise ValueError("VLV tension and metabolic_budget must be real numbers")
    try:
        tension = float(tension)
        metabolic_budget = float(metabolic_budget)
    except OverflowError:
        raise ValueError("VLV tension and metabolic_budget must be finite") from None
    if not (math.isfinite(tension) and math.isfinite(metabolic_budget)):
        raise ValueError("VLV tension and metabolic_budget must be finite")
    return tension, metabolic_budget


EXEC_DOMAIN = b"WEFT-IC-EXEC-V2:"


class FlatCombinatorVM:
    # Pure Lafont basis tags
    ERA = 0
    CON = 1
    DUP = 2
    # Weft metabolic & superposition extension tags
    VLV = 3
    FRC = 4
    SUP = 5
    FREE = 255

    PURE_LAFONT_TAGS = (ERA, CON, DUP)
    EXTENDED_WEFT_TAGS = (VLV, FRC, SUP)
    ARITY = NODE_ARITY

    def __init__(self, capacity: int = 4096):
        if isinstance(capacity, bool) or not isinstance(capacity, numbers.Integral) or capacity < 0:
            raise ValueError("capacity must be a nonnegative integer")
        self.capacity = int(capacity)
        self.tags = np.full(self.capacity, self.FREE, dtype=np.uint8)
        self.aux_tags = np.zeros(self.capacity, dtype=np.int16)
        self.ports = np.full((self.capacity, 3), -1, dtype=np.int32)
        self.peer_ports = np.full((self.capacity, 3), -1, dtype=np.int8)
        self.reductions = 0
        self.trace_log: List[Dict[str, Any]] = []
        self._initial_bcp: Optional[bytes] = None

    # ------------------------------------------------------------ building
    def _require_unsealed(self) -> None:
        if self._initial_bcp is not None:
            raise RuntimeError(
                "graph is sealed after the initial snapshot; only interact() may change it, "
                "so that every change is in the execution record"
            )

    def _free_slots(self, count: int) -> List[int]:
        free = np.flatnonzero(self.tags == self.FREE)
        if len(free) < count:
            raise MemoryError(f"Combinator rule requires {count} free arena slots")
        return [int(s) for s in free[:count]]

    def _place(self, idx: int, tag: int, aux_tag: int) -> None:
        self.tags[idx] = tag
        self.aux_tags[idx] = aux_tag
        self.ports[idx, :] = -1
        self.peer_ports[idx, :] = -1

    def alloc_node(self, tag: int, aux_tag: int = 0) -> int:
        """Add a node with all ports open, in the lowest free slot."""
        self._require_unsealed()
        tag = _checked_int(tag, "tag")
        aux_tag = _checked_int(aux_tag, "aux_tag")
        if tag not in self.ARITY:
            raise ValueError(f"unknown node tag {tag}")
        if not -32768 <= aux_tag <= 32767:
            raise ValueError(f"aux_tag {aux_tag} does not fit int16 storage")
        (idx,) = self._free_slots(1)
        self._place(idx, tag, aux_tag)
        return idx

    def free_node(self, idx: int) -> None:
        """Remove a node; ports wired to it become open."""
        self._require_unsealed()
        idx = _checked_int(idx, "node")
        if not 0 <= idx < self.capacity:
            raise ValueError(f"node {idx} is outside the arena")
        self._release(idx)

    def _release(self, idx: int) -> None:
        for i in range(3):
            self._open(idx, i)
        self.tags[idx] = self.FREE
        self.aux_tags[idx] = 0

    def _check_port(self, node: int, port: int) -> None:
        if not (0 <= node < self.capacity) or int(self.tags[node]) == self.FREE:
            raise ValueError(f"node {node} is not live")
        if not 0 <= port <= self.ARITY[int(self.tags[node])]:
            raise ValueError(f"port {port} is beyond the arity of node {node}")

    def _open(self, node: int, port: int) -> None:
        """Open (node, port) and the far end of its wire, if any."""
        m = int(self.ports[node, port])
        if m >= 0:
            j = int(self.peer_ports[node, port])
            self.ports[m, j] = -1
            self.peer_ports[m, j] = -1
        self.ports[node, port] = -1
        self.peer_ports[node, port] = -1

    def _link(self, p: Port, q: Port) -> None:
        (a, i), (b, j) = p, q
        self.ports[a, i], self.peer_ports[a, i] = b, j
        self.ports[b, j], self.peer_ports[b, j] = a, i

    def connect_ports(self, node_a: int, port_a: int, node_b: int, port_b: int) -> None:
        """Wire port `port_a` of `node_a` to port `port_b` of `node_b`.

        Any wire either port had before is cut, leaving its far end open.
        """
        self._require_unsealed()
        node_a = _checked_int(node_a, "node_a")
        port_a = _checked_int(port_a, "port_a")
        node_b = _checked_int(node_b, "node_b")
        port_b = _checked_int(port_b, "port_b")
        self._check_port(node_a, port_a)
        self._check_port(node_b, port_b)
        if (node_a, port_a) == (node_b, port_b):
            raise ValueError("a port cannot be wired to itself")
        self._open(node_a, port_a)
        self._open(node_b, port_b)
        self._link((node_a, port_a), (node_b, port_b))

    def peer(self, node: int, port: int) -> Optional[Port]:
        """The port wired to (node, port), or None if it is open."""
        node = _checked_int(node, "node")
        port = _checked_int(port, "port")
        if not 0 <= node < self.capacity or not 0 <= port < 3:
            raise ValueError(f"({node}, {port}) is outside the arena")
        m = int(self.ports[node, port])
        return None if m < 0 else (m, int(self.peer_ports[node, port]))

    # ------------------------------------------------------------ validity
    def live_nodes(self) -> List[int]:
        return [int(s) for s in np.flatnonzero(self.tags != self.FREE)]

    def check_net(self) -> None:
        """Raise ValueError unless the storage is a well-formed port graph.

        Checks tags, arity, port ranges and that every wire is reciprocal and
        joins two distinct ports of live nodes. Open ports are allowed.
        """
        validate_port_graph(
            ((s, int(self.tags[s]), self.ports[s].tolist(), self.peer_ports[s].tolist())
             for s in self.live_nodes()),
            self.capacity,
        )

    def is_active_pair(self, a: int, b: int) -> bool:
        try:
            a = _checked_int(a, "a")
            b = _checked_int(b, "b")
        except ValueError:
            return False
        if a == b or not (0 <= a < self.capacity and 0 <= b < self.capacity):
            return False
        if self.FREE in (int(self.tags[a]), int(self.tags[b])):
            return False
        return self.peer(a, 0) == (b, 0)

    def active_pairs(self) -> List[Tuple[int, int]]:
        out = []
        for a in self.live_nodes():
            p = self.peer(a, 0)
            if p is not None and p[1] == 0 and a < p[0]:
                out.append((a, p[0]))
        return out

    # ------------------------------------------------------------ records
    def snapshot_initial_graph(self) -> bytes:
        """Record the initial graph and seal it against edits outside interact()."""
        if self.reductions:
            raise RuntimeError("the initial snapshot must precede the first reduction")
        if self._initial_bcp is None:
            self._initial_bcp = serialize_graph_bcp(self)
        return self._initial_bcp

    # ------------------------------------------------------------ rewriting
    def _rewrite(self, removed_nodes: Iterable[int], through: List[Tuple[Port, Port]]) -> None:
        """Remove `removed_nodes`, joining wires along the rule's `through` links.

        Each removed port has its old wire and at most one through link. From
        every surviving port that touches a removed port, follow old wires and
        through links alternately until reaching a surviving port (the new
        wire) or an open end. Loops through the pair are contracted, and closed
        loops made only of removed ports vanish.
        """
        removed_nodes = list(removed_nodes)
        removed = {(n, i) for n in removed_nodes for i in range(3)}
        nxt: Dict[Port, Port] = {}
        for p, q in through:
            if p in nxt or q in nxt:
                raise AssertionError("a port has two through links")
            nxt[p], nxt[q] = q, p

        starts: List[Port] = []
        for r in sorted(removed):
            s = self.peer(*r)
            if s is not None and s not in removed:
                starts.append(s)
        starts += [p for p in nxt if p not in removed]

        result: Dict[Port, Optional[Port]] = {}
        limit = 2 * len(removed) + 2
        for s in starts:
            if s in result:
                continue
            if s in nxt:
                cur, via = nxt[s], "through"
            else:
                cur, via = self.peer(*s), "wire"
            hops = 0
            while cur is not None and cur in removed:
                hops += 1
                if hops > limit:
                    raise AssertionError("path contraction did not terminate")
                if via == "wire":
                    cur, via = nxt.get(cur), "through"
                else:
                    cur, via = self.peer(*cur), "wire"
            result[s] = cur
            if cur is not None:
                result[cur] = s

        for n in removed_nodes:
            self.tags[n] = self.FREE
            self.aux_tags[n] = 0
            self.ports[n, :] = -1
            self.peer_ports[n, :] = -1
        for s, t in result.items():
            if t is None:
                self.ports[s] = -1
                self.peer_ports[s] = -1
            else:
                self._link(s, t)

    def interact(
        self,
        a: int,
        b: int,
        tension: float = 22.0,
        metabolic_budget: float = 100.0,
    ) -> str:
        a = _checked_int(a, "a")
        b = _checked_int(b, "b")
        tension, metabolic_budget = _checked_valve_inputs(tension, metabolic_budget)
        if not self.is_active_pair(a, b):
            raise ValueError(f"({a}, {b}) is not an active pair (principal ports wired together)")
        ta, tb = int(self.tags[a]), int(self.tags[b])
        la, lb = int(self.aux_tags[a]), int(self.aux_tags[b])
        if self.FRC in (ta, tb):
            raise ValueError("FRC has no interaction rule")

        annihilates = (
            (ta == tb and la == lb and ta in (self.CON, self.DUP, self.SUP))
            or ({ta, tb} == {self.DUP, self.SUP} and la == lb)
        )
        if ta == self.VLV or tb == self.VLV:
            t_check = verify_tension_bound(tension, max_tension=TENSION_MAX)
            valve_passes = t_check["accepted"] and metabolic_budget > 0.0
            required_slots = 0 if valve_passes else 1
        elif ta == self.ERA and tb == self.ERA:
            required_slots = 0
        elif ta == self.ERA or tb == self.ERA:
            required_slots = 2
        else:
            required_slots = 0 if annihilates else 4
        # Preflight: reserve every slot the rule needs before anything changes.
        # The old pair stays live during the rule, so new nodes never reuse it.
        slots = self._free_slots(required_slots)
        if self._initial_bcp is None:
            self.snapshot_initial_graph()

        entry: Dict[str, Any] = {"a": a, "b": b}
        # 0. Weft metabolic valve (VLV = 3)
        if ta == self.VLV or tb == self.VLV:
            vlv, peer = (a, b) if ta == self.VLV else (b, a)
            if valve_passes:
                self._rewrite([vlv], [((vlv, 0), (vlv, 1))])
                op = "VLV_PASS"
            else:
                (era,) = slots
                self._place(era, self.ERA, 0)
                self.tags[vlv] = self.FRC
                self.ports[vlv, 0] = -1
                self.peer_ports[vlv, 0] = -1
                self._link((era, 0), (peer, 0))
                op = "VLV_EXCISE_TO_FRC"
            entry.update(tension=tension, metabolic_budget=metabolic_budget)

        # 1. Erasure
        elif ta == self.ERA and tb == self.ERA:
            self._rewrite([a, b], [])
            op = "ERA_ERA"
        elif ta == self.ERA or tb == self.ERA:
            era_idx, other = (a, b) if ta == self.ERA else (b, a)
            e1, e2 = slots
            self._place(e1, self.ERA, 0)
            self._place(e2, self.ERA, 0)
            self._rewrite([era_idx, other], [((other, 1), (e1, 0)), ((other, 2), (e2, 0))])
            op = f"ERA_PROPAGATE({e1},{e2})"

        # 2. Annihilation: CON-CON, DUP(L)-DUP(L), SUP(L)-SUP(L), DUP(L)-SUP(L)
        elif annihilates:
            self._rewrite([a, b], [((a, 1), (b, 1)), ((a, 2), (b, 2))])
            op = f"ANNIHILATE(tagA={ta},tagB={tb},label={la})"

        # 3. Commutation: CON-DUP, DUP(L)-DUP(M), and CON/DUP/SUP mixes
        else:
            a1, a2, b1, b2 = slots
            self._place(a1, tb, lb)
            self._place(a2, tb, lb)
            self._place(b1, ta, la)
            self._place(b2, ta, la)
            self._link((a1, 1), (b1, 1))
            self._link((a1, 2), (b2, 1))
            self._link((a2, 1), (b1, 2))
            self._link((a2, 2), (b2, 2))
            self._rewrite(
                [a, b],
                [((a, 1), (a1, 0)), ((a, 2), (a2, 0)), ((b, 1), (b1, 0)), ((b, 2), (b2, 0))],
            )
            op = f"COMMUTE({a1},{a2},{b1},{b2})"

        self.reductions += 1
        entry.update(step=self.reductions, op=op)
        self.trace_log.append(entry)
        return op

    def normalize(self, max_steps: int = 10_000, **kwargs: float) -> int:
        """Reduce the lowest active pair until none remain; return the step count."""
        max_steps = _checked_int(max_steps, "max_steps")
        if max_steps < 0:
            raise ValueError(f"max_steps must be nonnegative, got {max_steps}")
        unknown = sorted(set(kwargs) - {"tension", "metabolic_budget"})
        if unknown:
            raise TypeError(
                f"normalize() got unexpected keyword argument(s): {', '.join(unknown)}"
            )
        # Check valve inputs before the first reduction, even when no pair
        # is live, so a bad value is never silently ignored (#384).
        tension, metabolic_budget = _checked_valve_inputs(
            kwargs.get("tension", 22.0), kwargs.get("metabolic_budget", 100.0)
        )
        kwargs = {"tension": tension, "metabolic_budget": metabolic_budget}
        steps = 0
        while steps < max_steps:
            pairs = [p for p in self.active_pairs() if self.FRC not in (int(self.tags[p[0]]), int(self.tags[p[1]]))]
            if not pairs:
                break
            self.interact(*pairs[0], **kwargs)
            steps += 1
        return steps

    def compute_execution_commitment(self) -> Dict[str, Any]:
        """
        Compute the graph-committed execution trace digest (#21, #29, PROGRAM.md Phase 4):
          `H(initial_graph_bcp || canonical_step_log_json || final_graph_bcp)`
        """
        initial_bcp = self._initial_bcp if self._initial_bcp is not None else serialize_graph_bcp(self)
        return _commitment_record(self.capacity, initial_bcp, self.trace_log, serialize_graph_bcp(self),
                                  self.reductions, len(self.live_nodes()))


def _commitment_record(capacity: int, initial_bcp: bytes, steps: List[Dict[str, Any]], final_bcp: bytes,
                       reductions: int, active_nodes: int) -> Dict[str, Any]:
    step_json = json.dumps(steps, sort_keys=True, separators=(",", ":")).encode("utf-8")
    h = hashlib.sha256()
    h.update(EXEC_DOMAIN)
    h.update(initial_bcp)
    h.update(b":STEPS:")
    h.update(step_json)
    h.update(b":FINAL:")
    h.update(final_bcp)
    return {
        "status": "PASS" if reductions > 0 else "FAIL",
        "bcp_version": BCP_VERSION,
        "capacity": capacity,
        "reductions_executed": reductions,
        "active_nodes_remaining": active_nodes,
        "initial_graph_sha256": "0x" + hashlib.sha256(initial_bcp).hexdigest(),
        "final_graph_sha256": "0x" + hashlib.sha256(final_bcp).hexdigest(),
        "bcp_byte_length": len(final_bcp),
        "trace_commitment_sha256": "0x" + h.hexdigest(),
        "steps": [dict(s) for s in steps],
    }


def _checked_step_pair(step: Any, n: int) -> Tuple[int, int]:
    """Return a step record's (a, b), or raise ValueError naming step `n`.

    `step`, `a`, and `b` must be exact ints. Records are JSON-shaped, and
    equality alone would let True and 1.0 pass as step 1 while int() would
    truncate 0.9 to node 0 and coerce "1" to node 1 (#259).
    """
    if not isinstance(step, dict):
        raise ValueError(f"step {n}: not a step record")
    extra = sorted(set(step) - {"step", "a", "b", "op", "tension", "metabolic_budget"})
    if extra:
        raise ValueError(f"step {n}: unknown field(s): {', '.join(extra)}")
    if type(step.get("step")) is not int or step["step"] != n:
        raise ValueError(f"step {n}: numbered {step.get('step')!r}")
    a, b = step.get("a"), step.get("b")
    if type(a) is not int or type(b) is not int:
        raise ValueError(f"step {n}: a and b must be integers, got {a!r} and {b!r}")
    if ("tension" in step) != ("metabolic_budget" in step):
        raise ValueError(f"step {n}: tension and metabolic_budget must appear together")
    if "tension" in step:
        try:
            _checked_valve_inputs(step["tension"], step["metabolic_budget"])
        except ValueError as exc:
            raise ValueError(f"step {n}: {exc}") from None
    return a, b


def _check_step_valve_fields(step: Dict[str, Any], trace_entry: Dict[str, Any], n: int) -> None:
    """Raise ValueError unless a step's valve inputs are the ones replay used.

    Only a VLV step records tension and metabolic_budget in the trace.
    Valve inputs on any other step were never read, so a record carrying
    them does not describe the execution that replayed (#384).
    """
    if "tension" not in step:
        return
    if "tension" not in trace_entry:
        raise ValueError(f"step {n}: tension and metabolic_budget on a step that is not a VLV step")
    if float(step["tension"]) != trace_entry["tension"] or float(step["metabolic_budget"]) != trace_entry["metabolic_budget"]:
        raise ValueError(f"step {n}: tension and metabolic_budget differ on replay")


def replay_execution(initial_bcp: bytes, steps: List[Dict[str, Any]]) -> FlatCombinatorVM:
    """Re-run `steps` from the initial graph, checking each step's op as it goes.

    Raises ValueError if a step is not an active pair, or yields a different op.
    """
    if not isinstance(steps, (list, tuple)):
        raise ValueError("steps must be a list of step records")
    vm = deserialize_graph_bcp(initial_bcp)
    vm.snapshot_initial_graph()
    for n, step in enumerate(steps, start=1):
        a, b = _checked_step_pair(step, n)
        kwargs = {k: step[k] for k in ("tension", "metabolic_budget") if k in step}
        op = vm.interact(a, b, **kwargs)
        if op != step.get("op"):
            raise ValueError(f"step {n}: replay gave {op!r}, record says {step.get('op')!r}")
        _check_step_valve_fields(step, vm.trace_log[-1], n)
    return vm


def verify_execution(
    initial_bcp: bytes,
    steps: List[Dict[str, Any]],
    final_bcp: bytes,
    *,
    strict: bool = True,
) -> Dict[str, Any]:
    """Check an execution by replaying it from `initial_bcp` (#77).

    Each step is applied through `interact`, so a step that is not an active
    pair fails the replay. With strict=True (the default) the op each step
    produces must also match the recorded op. With strict=False the recorded
    op labels are not compared; only the replay and the final graph are
    checked.

    Returns {"status", "first_failing_step", "commitment", "reasons"}.
    "commitment" is the recomputed commitment record when the replay runs to
    the end, including when the final graph differs. It is None when the
    replay could not finish. "first_failing_step" is the 1-based number of
    the first step that failed, or None when the failure is in the graphs
    rather than in a step.
    """
    reasons: List[str] = []
    first_failing_step: Optional[int] = None
    if not isinstance(strict, bool):
        return {
            "status": "FAIL",
            "first_failing_step": None,
            "commitment": None,
            "reasons": [f"strict must be True or False, got {strict!r}"],
        }
    if not isinstance(steps, (list, tuple)):
        return {
            "status": "FAIL",
            "first_failing_step": None,
            "commitment": None,
            "reasons": ["steps must be a list of step records"],
        }
    try:
        vm = deserialize_graph_bcp(initial_bcp)
    except (ValueError, TypeError, MemoryError) as exc:
        return {
            "status": "FAIL",
            "first_failing_step": None,
            "commitment": None,
            "reasons": [f"initial graph does not decode: {exc}"],
        }
    vm.snapshot_initial_graph()
    for n, step in enumerate(steps, start=1):
        try:
            a, b = _checked_step_pair(step, n)
        except ValueError as exc:
            reasons.append(str(exc))
            first_failing_step = n
            break
        if strict and not vm.is_active_pair(a, b):
            reasons.append(f"step {n}: ({a}, {b}) is not an active pair")
            first_failing_step = n
            break
        kwargs = {k: step[k] for k in ("tension", "metabolic_budget") if k in step}
        try:
            op = vm.interact(a, b, **kwargs)
        except (ValueError, KeyError, TypeError, MemoryError) as exc:
            reasons.append(f"step {n}: replay failed: {exc}")
            first_failing_step = n
            break
        if strict and op != step.get("op"):
            reasons.append(f"step {n}: replay gave {op!r}, record says {step.get('op')!r}")
            first_failing_step = n
            break
        try:
            _check_step_valve_fields(step, vm.trace_log[-1], n)
        except ValueError as exc:
            reasons.append(str(exc))
            first_failing_step = n
            break
    commitment = None
    if first_failing_step is None:
        replayed_final = serialize_graph_bcp(vm)
        if not isinstance(final_bcp, (bytes, bytearray, memoryview)):
            reasons.append(f"final_bcp must be bytes, got {type(final_bcp).__name__}")
        elif replayed_final != bytes(final_bcp):
            reasons.append("final graph does not match final_bcp")
        commitment = _commitment_record(
            vm.capacity, initial_bcp, vm.trace_log,
            replayed_final, vm.reductions, len(vm.live_nodes()),
        )
        if not reasons:
            # A finished replay with a matching final is a pass, including a
            # zero-step identity record (replay_execution also accepts that).
            commitment["status"] = "PASS"
    return {
        "status": "FAIL" if reasons else "PASS",
        "first_failing_step": first_failing_step,
        "commitment": commitment,
        "reasons": reasons,
    }


def verify_execution_record(initial_bcp: bytes, record: Dict[str, Any]) -> Dict[str, Any]:
    """Check a record by replaying it from `initial_bcp`.

    PASS means: the bytes match the record's initial hash, every step is a legal
    reduction giving the recorded op, and every field of the recomputed record
    equals the supplied record's field, with exact types. Extra keys in the
    supplied record are not checked. It says nothing about why the steps were
    chosen, or about any VLV inputs beyond those recorded.
    """
    reasons = []
    if not isinstance(record, dict):
        return {"status": "FAIL", "reasons": [f"record must be a dict, got {type(record).__name__}"]}
    if not isinstance(initial_bcp, (bytes, bytearray, memoryview)):
        return {"status": "FAIL", "reasons": [f"initial_bcp must be bytes, got {type(initial_bcp).__name__}"]}
    initial_bcp = bytes(initial_bcp)
    if "0x" + hashlib.sha256(initial_bcp).hexdigest() != record.get("initial_graph_sha256"):
        reasons.append("initial graph does not match the record's initial_graph_sha256")
    try:
        vm = replay_execution(initial_bcp, record.get("steps", []))
    except (ValueError, KeyError, TypeError, MemoryError) as exc:
        reasons.append(f"replay failed: {exc}")
    else:
        again = _commitment_record(vm.capacity, initial_bcp, vm.trace_log, serialize_graph_bcp(vm),
                                   vm.reductions, len(vm.live_nodes()))
        # Compare every recomputed field, not only the two hashes. Exact
        # types, so True does not pass as 1 and 1.0 does not pass as 1.
        # initial_graph_sha256 is checked above; steps are checked by the
        # replay itself.
        for key, value in again.items():
            if key in ("initial_graph_sha256", "steps"):
                continue
            if type(record.get(key)) is not type(value) or record.get(key) != value:
                reasons.append(f"{key} differs on replay")
    return {"status": "FAIL" if reasons else "PASS", "reasons": reasons}


def run_combinator_self_test() -> Dict[str, Any]:
    """Reduce a small net to normal form and check its record replays.

    The net exercises annihilation with a wire looped across the pair,
    commutation of a CON whose aux ports are wired to each other, and erasure.
    It is built in full before the snapshot; every change after that is a
    reduction of an active pair.
    """
    vm = FlatCombinatorVM(capacity=64)
    # Allocation order sets the reduction order: normalize() takes the lowest
    # active pair, so c2-c3 annihilates first and leaves c1's aux ports looped.
    c2, c3 = vm.alloc_node(vm.CON), vm.alloc_node(vm.CON)
    c1, d1 = vm.alloc_node(vm.CON), vm.alloc_node(vm.DUP, aux_tag=1)
    e0, d2 = vm.alloc_node(vm.ERA), vm.alloc_node(vm.DUP, aux_tag=2)
    vm.connect_ports(c1, 0, d1, 0)
    vm.connect_ports(c2, 0, c3, 0)
    vm.connect_ports(e0, 0, d2, 0)
    vm.connect_ports(c1, 1, c2, 1)
    vm.connect_ports(c1, 2, c3, 1)
    vm.connect_ports(c2, 2, c3, 2)  # loops across the c2-c3 pair
    vm.connect_ports(d1, 1, d2, 1)
    # d1.2 and d2.2 stay open: the net's interface.
    vm.check_net()
    initial = vm.snapshot_initial_graph()
    vm.normalize()
    vm.check_net()
    record = vm.compute_execution_commitment()
    record["replay"] = verify_execution_record(initial, record)["status"]
    if record["replay"] != "PASS":
        record["status"] = "FAIL"
    return record


run_ic_verification = run_combinator_self_test
