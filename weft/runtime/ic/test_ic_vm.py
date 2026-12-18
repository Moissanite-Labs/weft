#!/usr/bin/env python3
"""Unit tests for Codebase C3 (`weft/runtime/ic`): rules, records and replay (#21, #29, #52, #66, #77)."""

import unittest

import weft.runtime.ic.ic_vm as ic_vm
from weft.runtime.ic import (
    FlatCombinatorVM,
    deserialize_graph_bcp,
    graph_state_sha256,
    replay_execution,
    run_combinator_self_test,
    serialize_graph_bcp,
    verify_execution,
    verify_execution_record,
)


def pair(ta, tb, la=0, lb=0, capacity=64):
    vm = FlatCombinatorVM(capacity=capacity)
    a, b = vm.alloc_node(ta, aux_tag=la), vm.alloc_node(tb, aux_tag=lb)
    vm.connect_ports(a, 0, b, 0)
    return vm, a, b


class TestRules(unittest.TestCase):
    def test_annihilation_joins_aux_wires_port_to_port(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        left, right = vm.alloc_node(vm.CON), vm.alloc_node(vm.CON)
        vm.connect_ports(a, 1, left, 2)
        vm.connect_ports(b, 1, right, 1)
        self.assertIn("ANNIHILATE", vm.interact(a, b))
        self.assertEqual(vm.peer(left, 2), (right, 1))
        self.assertEqual(vm.peer(right, 1), (left, 2))
        vm.check_net()

    def test_dup_label_annihilation_vs_commutation(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.DUP, FlatCombinatorVM.DUP, 7, 7)
        self.assertIn("ANNIHILATE", vm.interact(a, b))
        vm, a, b = pair(FlatCombinatorVM.DUP, FlatCombinatorVM.DUP, 7, 9)
        self.assertIn("COMMUTE", vm.interact(a, b))
        vm.check_net()

    def test_erasing_a_self_looped_dup_leaves_an_era_era_pair(self) -> None:
        """#66: the two new ERAs must be wired to each other, not to the freed DUP."""
        vm, era, dup = pair(FlatCombinatorVM.ERA, FlatCombinatorVM.DUP, 0, 1)
        vm.connect_ports(dup, 1, dup, 2)
        op = vm.interact(era, dup)
        e1, e2 = (int(x) for x in op[op.index("(") + 1:-1].split(","))
        self.assertEqual(vm.peer(e1, 0), (e2, 0))
        self.assertEqual(vm.active_pairs(), [(min(e1, e2), max(e1, e2))])
        vm.check_net()

    def test_commuting_a_self_looped_con_wires_its_copies_together(self) -> None:
        """#66: CON-DUP with the CON's aux ports looped together."""
        vm, con, dup = pair(FlatCombinatorVM.CON, FlatCombinatorVM.DUP, 0, 1)
        vm.connect_ports(con, 1, con, 2)
        op = vm.interact(con, dup)
        a1, a2, _b1, _b2 = (int(x) for x in op[op.index("(") + 1:-1].split(","))
        self.assertEqual(vm.peer(a1, 0), (a2, 0))
        vm.check_net()

    def test_multi_edges_are_kept_apart(self) -> None:
        """#52: crossed and parallel double wires are different nets and stay different."""
        def net(crossed):
            vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
            x, y = vm.alloc_node(vm.DUP, aux_tag=1), vm.alloc_node(vm.DUP, aux_tag=2)
            vm.connect_ports(x, 0, y, 0)
            vm.connect_ports(a, 1, x, 1)
            vm.connect_ports(a, 2, x, 2)
            vm.connect_ports(b, 1, y, 2 if crossed else 1)
            vm.connect_ports(b, 2, y, 1 if crossed else 2)
            return vm, a, b, x, y

        (p, pa, pb, px, py), (c, ca, cb, cx, cy) = net(False), net(True)
        self.assertNotEqual(serialize_graph_bcp(p), serialize_graph_bcp(c))
        p.interact(pa, pb)
        c.interact(ca, cb)
        self.assertEqual(p.peer(px, 1), (py, 1))
        self.assertEqual(c.peer(cx, 1), (cy, 2))

    def test_non_active_pairs_are_rejected_without_change(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.DUP)
        c = vm.alloc_node(vm.CON)
        vm.connect_ports(c, 0, a, 1)  # principal to aux: not active
        before = serialize_graph_bcp(vm)
        for x, y in ((a, c), (c, a), (a, a), (a, 63), (b, c)):
            with self.subTest(pair=(x, y)):
                with self.assertRaises(ValueError):
                    vm.interact(x, y)
        self.assertEqual(serialize_graph_bcp(vm), before)
        self.assertEqual(vm.reductions, 0)
        self.assertIsNone(vm._initial_bcp)

    def test_frc_has_no_rule(self) -> None:
        vm, v, c = pair(FlatCombinatorVM.VLV, FlatCombinatorVM.CON)
        vm.interact(v, c, tension=92.5)
        era = vm.peer(c, 0)[0]
        self.assertEqual(int(vm.tags[era]), vm.ERA)
        self.assertEqual(int(vm.tags[v]), vm.FRC)
        self.assertIsNone(vm.peer(v, 0))
        self.assertEqual(vm.active_pairs(), [tuple(sorted((era, c)))])

    def test_valve_pass_hands_the_output_wire_to_the_peer(self) -> None:
        vm, v, c = pair(FlatCombinatorVM.VLV, FlatCombinatorVM.CON)
        anchor = vm.alloc_node(vm.CON)
        vm.connect_ports(v, 1, anchor, 1)
        self.assertEqual(vm.interact(v, c, tension=24.0, metabolic_budget=50.0), "VLV_PASS")
        self.assertEqual(vm.peer(c, 0), (anchor, 1))
        vm.check_net()

    def test_ports_beyond_arity_cannot_be_wired(self) -> None:
        vm = FlatCombinatorVM(capacity=8)
        e, c = vm.alloc_node(vm.ERA), vm.alloc_node(vm.CON)
        with self.assertRaises(ValueError):
            vm.connect_ports(e, 1, c, 1)

    def test_node_port_tag_and_label_arguments_must_be_integers(self) -> None:
        # #265: int() coercion acted on a node the caller did not name, and
        # an aux_tag past int16 wrapped to a different label.
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        c = vm.alloc_node(vm.CON)
        bad_calls = [
            lambda: vm.alloc_node(True),
            lambda: vm.alloc_node(1.9),
            lambda: vm.alloc_node("1"),
            lambda: vm.alloc_node(vm.CON, aux_tag=True),
            lambda: vm.alloc_node(vm.CON, aux_tag=0.9),
            lambda: vm.alloc_node(vm.DUP, aux_tag=32768),
            lambda: vm.alloc_node(vm.DUP, aux_tag=-32769),
            lambda: vm.connect_ports(True, 0, c, 0),
            lambda: vm.connect_ports(a, 0.9, c, 0),
            lambda: vm.connect_ports(a, 1, "2", 0),
            lambda: vm.free_node(True),
            lambda: vm.free_node(0.9),
            lambda: vm.free_node(-1),
            lambda: vm.free_node(99),
            lambda: vm.peer(True, 0),
            lambda: vm.peer(a, "0"),
            lambda: vm.peer(99, 0),
            lambda: vm.peer(a, 3),
            lambda: vm.interact(True, b),
            lambda: vm.interact(a, "1"),
            lambda: vm.normalize(max_steps=True),
            lambda: vm.normalize(max_steps=1.9),
        ]
        for call in bad_calls:
            with self.subTest(call=call):
                with self.assertRaises(ValueError):
                    call()
        self.assertEqual(vm.live_nodes(), [a, b, c])
        self.assertEqual(vm.peer(a, 0), (b, 0))
        self.assertEqual(vm.reductions, 0)
        self.assertFalse(vm.is_active_pair(True, b))
        self.assertFalse(vm.is_active_pair(a, 1.0))
        self.assertTrue(vm.is_active_pair(a, b))
        # The int16 endpoints and plain ints still work.
        lo = vm.alloc_node(vm.DUP, aux_tag=-32768)
        hi = vm.alloc_node(vm.DUP, aux_tag=32767)
        self.assertEqual(int(vm.aux_tags[lo]), -32768)
        self.assertEqual(int(vm.aux_tags[hi]), 32767)


class TestRecords(unittest.TestCase):
    def test_graph_is_sealed_after_snapshot(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        vm.snapshot_initial_graph()
        for edit in (lambda: vm.alloc_node(vm.CON), lambda: vm.connect_ports(a, 1, b, 1), lambda: vm.free_node(a)):
            with self.assertRaises(RuntimeError):
                edit()

    def test_same_steps_on_different_graphs_commit_differently(self) -> None:
        """#21/#29: the commitment covers the graphs, not just the step list."""
        def run(crossed):
            vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
            vm.connect_ports(a, 1, b, 2 if crossed else 1)
            vm.interact(a, b)
            return vm.compute_execution_commitment()

        x, y = run(False), run(True)
        self.assertEqual(x["steps"], y["steps"])
        self.assertNotEqual(x["initial_graph_sha256"], y["initial_graph_sha256"])
        self.assertNotEqual(x["trace_commitment_sha256"], y["trace_commitment_sha256"])

    def test_self_test_reaches_normal_form_and_replays(self) -> None:
        res = run_combinator_self_test()
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["replay"], "PASS")
        self.assertEqual(res["reductions_executed"], 6)
        self.assertTrue(res["trace_commitment_sha256"].startswith("0x"))

    def test_replay_verifier_catches_tampering(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.DUP)
        e = vm.alloc_node(vm.ERA)
        vm.connect_ports(a, 1, e, 0)
        initial = vm.snapshot_initial_graph()
        vm.normalize()
        record = vm.compute_execution_commitment()
        self.assertEqual(verify_execution_record(initial, record)["status"], "PASS")

        bad_op = {**record, "steps": [dict(s) for s in record["steps"]]}
        bad_op["steps"][0]["op"] = "ANNIHILATE(tagA=1,tagB=2,label=0)"
        self.assertEqual(verify_execution_record(initial, bad_op)["status"], "FAIL")

        bad_pair = {**record, "steps": [dict(s) for s in record["steps"]]}
        bad_pair["steps"][0]["b"] = e
        self.assertEqual(verify_execution_record(initial, bad_pair)["status"], "FAIL")

        dropped = {**record, "steps": record["steps"][:-1]}
        self.assertEqual(verify_execution_record(initial, dropped)["status"], "FAIL")

        other = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)[0]
        self.assertEqual(verify_execution_record(serialize_graph_bcp(other), record)["status"], "FAIL")

    def test_replay_verifier_catches_forged_record_fields(self) -> None:
        """#257: fields beyond the two hashes are checked against the replay."""
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        initial = vm.snapshot_initial_graph()
        vm.interact(a, b)
        record = vm.compute_execution_commitment()
        self.assertEqual(verify_execution_record(initial, record)["status"], "PASS")
        # Extra keys stay allowed; the self-test record carries a replay key.
        self.assertEqual(
            verify_execution_record(initial, {**record, "replay": "PASS"})["status"], "PASS")

        forged = {
            "status": "FAIL",
            "bcp_version": 99,
            "capacity": 1,
            "reductions_executed": 999999,
            "active_nodes_remaining": 42,
            "bcp_byte_length": 1,
        }
        for key, value in forged.items():
            with self.subTest(key=key):
                res = verify_execution_record(initial, {**record, key: value})
                self.assertEqual(res["status"], "FAIL")
                self.assertIn(f"{key} differs on replay", res["reasons"])

        # Exact types: a bool or a float does not pass as the integer field.
        for key, value in (("reductions_executed", True), ("capacity", 64.0)):
            with self.subTest(key=key, value=value):
                res = verify_execution_record(initial, {**record, key: value})
                self.assertEqual(res["status"], "FAIL")

    def test_bcp_roundtrip_preserves_continuation(self) -> None:
        """A snapshot taken mid-run fixes every later step (lowest-free-slot allocation).

        This net never reaches normal form (the CON-DUP pair keeps copying
        itself), so both runs stop after the same 12 steps.
        """
        vm = FlatCombinatorVM(capacity=256)
        nodes = [vm.alloc_node(t, aux_tag=l) for t, l in ((1, 0), (2, 1), (1, 0), (2, 2), (0, 0), (2, 1))]
        vm.connect_ports(nodes[0], 0, nodes[1], 0)
        vm.connect_ports(nodes[2], 0, nodes[3], 0)
        vm.connect_ports(nodes[4], 0, nodes[5], 0)
        vm.connect_ports(nodes[0], 1, nodes[3], 1)
        vm.connect_ports(nodes[1], 2, nodes[2], 2)
        vm.interact(nodes[0], nodes[1])
        mid = serialize_graph_bcp(vm)
        resumed = deserialize_graph_bcp(mid)
        self.assertEqual(serialize_graph_bcp(resumed), mid)
        self.assertEqual(graph_state_sha256(resumed), graph_state_sha256(vm))
        self.assertEqual(vm.normalize(max_steps=12), 12)
        self.assertEqual(resumed.normalize(max_steps=12), 12)
        self.assertEqual(serialize_graph_bcp(resumed), serialize_graph_bcp(vm))
        self.assertEqual(replay_execution(mid, resumed.trace_log).trace_log, resumed.trace_log)



class TestVerifyExecution(unittest.TestCase):
    """#77: the named `verify_execution` entry point and its return contract."""

    def run_net(self):
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.DUP)
        e = vm.alloc_node(vm.ERA)
        vm.connect_ports(a, 1, e, 0)
        initial = vm.snapshot_initial_graph()
        vm.normalize()
        record = vm.compute_execution_commitment()
        return initial, record, serialize_graph_bcp(vm), e

    def test_valid_record_passes_and_returns_recomputed_commitment(self) -> None:
        initial, record, final, _e = self.run_net()
        res = verify_execution(initial, record["steps"], final)
        self.assertEqual(res["status"], "PASS")
        self.assertIsNone(res["first_failing_step"])
        self.assertEqual(res["reasons"], [])
        self.assertEqual(res["commitment"]["trace_commitment_sha256"], record["trace_commitment_sha256"])
        self.assertEqual(res["commitment"]["final_graph_sha256"], record["final_graph_sha256"])

    def test_self_test_record_passes(self) -> None:
        """The fixed self-test record verifies through the new entry point."""
        captured = []

        class Capturing(FlatCombinatorVM):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                captured.append(self)

        original = ic_vm.FlatCombinatorVM
        ic_vm.FlatCombinatorVM = Capturing
        try:
            record = ic_vm.run_combinator_self_test()
        finally:
            ic_vm.FlatCombinatorVM = original
        vm = captured[0]
        res = verify_execution(vm._initial_bcp, vm.trace_log, serialize_graph_bcp(vm))
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["commitment"]["trace_commitment_sha256"], record["trace_commitment_sha256"])

    def test_non_active_step_fails_at_that_step(self) -> None:
        initial, record, final, e = self.run_net()
        steps = [dict(s) for s in record["steps"]]
        steps[0]["b"] = e  # (a, e) is not an active pair
        res = verify_execution(initial, steps, final)
        self.assertEqual(res["status"], "FAIL")
        self.assertEqual(res["first_failing_step"], 1)
        self.assertIsNone(res["commitment"])

    def test_wrong_op_fails_strict_and_passes_non_strict(self) -> None:
        initial, record, final, _e = self.run_net()
        steps = [dict(s) for s in record["steps"]]
        steps[0]["op"] = "ANNIHILATE(tagA=1,tagB=2,label=0)"
        self.assertEqual(verify_execution(initial, steps, final)["first_failing_step"], 1)
        res = verify_execution(initial, steps, final, strict=False)
        self.assertEqual(res["status"], "PASS")

    def test_swapped_final_graph_fails_without_a_failing_step(self) -> None:
        initial, record, _final, _e = self.run_net()
        other = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)[0]
        res = verify_execution(initial, record["steps"], serialize_graph_bcp(other))
        self.assertEqual(res["status"], "FAIL")
        self.assertIsNone(res["first_failing_step"])
        self.assertIn("final graph", res["reasons"][0])

    def test_dropped_step_fails_on_final_graph(self) -> None:
        initial, record, final, _e = self.run_net()
        res = verify_execution(initial, record["steps"][:-1], final)
        self.assertEqual(res["status"], "FAIL")
        self.assertIsNone(res["first_failing_step"])

    def test_misnumbered_step_fails_at_that_step(self) -> None:
        initial, record, final, _e = self.run_net()
        steps = [dict(s) for s in record["steps"]]
        steps[0]["step"] = 99
        res = verify_execution(initial, steps, final)
        self.assertEqual(res["status"], "FAIL")
        self.assertEqual(res["first_failing_step"], 1)

    def test_non_integer_step_fields_fail_at_that_step(self) -> None:
        """#259: bool, float, and string step fields must not coerce to ints."""
        initial, record, final, _e = self.run_net()
        first = record["steps"][0]
        forged = [
            {"step": True, "a": bool(first["a"]), "b": bool(first["b"])},
            {"step": 1.0, "a": first["a"] + 0.9, "b": first["b"] + 0.9},
            {"a": float(first["a"]), "b": float(first["b"])},
            {"a": str(first["a"]), "b": str(first["b"])},
            {"a": None},
        ]
        for fields in forged:
            with self.subTest(fields=fields):
                steps = [dict(s) for s in record["steps"]]
                steps[0].update(fields)
                res = verify_execution(initial, steps, final)
                self.assertEqual(res["status"], "FAIL")
                self.assertEqual(res["first_failing_step"], 1)
                self.assertIsNone(res["commitment"])
                bad_record = {**record, "steps": steps}
                self.assertEqual(verify_execution_record(initial, bad_record)["status"], "FAIL")
                with self.assertRaises(ValueError):
                    replay_execution(initial, steps)

    def test_undecodable_initial_graph_fails(self) -> None:
        _initial, record, final, _e = self.run_net()
        res = verify_execution(b"not a bcp packet", record["steps"], final)
        self.assertEqual(res["status"], "FAIL")
        self.assertIsNone(res["commitment"])
        self.assertIsNone(res["first_failing_step"])

    def test_missing_step_field_fails_at_that_step(self) -> None:
        initial, record, final, _e = self.run_net()
        steps = [dict(s) for s in record["steps"]]
        steps[0].pop("step")
        res = verify_execution(initial, steps, final)
        self.assertEqual(res["status"], "FAIL")
        self.assertEqual(res["first_failing_step"], 1)
        self.assertIsNone(res["commitment"])

    def test_swapped_final_graph_returns_recomputed_commitment(self) -> None:
        initial, record, _final, _e = self.run_net()
        other = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)[0]
        res = verify_execution(initial, record["steps"], serialize_graph_bcp(other))
        self.assertEqual(res["status"], "FAIL")
        self.assertIsNone(res["first_failing_step"])
        self.assertIn("final graph", res["reasons"][0])
        self.assertIsNotNone(res["commitment"])
        self.assertEqual(res["commitment"]["trace_commitment_sha256"], record["trace_commitment_sha256"])
        self.assertEqual(res["commitment"]["final_graph_sha256"], record["final_graph_sha256"])

    def test_zero_step_record_statuses_agree(self) -> None:
        vm, _a, _b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        initial = vm.snapshot_initial_graph()
        final = serialize_graph_bcp(vm)
        res = verify_execution(initial, [], final)
        self.assertEqual(res["status"], "PASS")
        self.assertIsNone(res["first_failing_step"])
        self.assertEqual(res["reasons"], [])
        self.assertIsNotNone(res["commitment"])
        self.assertEqual(res["commitment"]["status"], res["status"])
        self.assertEqual(res["commitment"]["reductions_executed"], 0)


class TestStepRecordBoundary(unittest.TestCase):
    """#384: step fields are checked exactly, and bad arguments fail early."""

    def con_record(self):
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        initial = vm.snapshot_initial_graph()
        vm.normalize()
        return initial, vm.compute_execution_commitment(), serialize_graph_bcp(vm)

    def test_extra_step_field_fails_everywhere(self) -> None:
        initial, record, final = self.con_record()
        steps = [dict(record["steps"][0], note="forged")]
        res = verify_execution(initial, steps, final)
        self.assertEqual(res["status"], "FAIL")
        self.assertEqual(res["first_failing_step"], 1)
        self.assertEqual(verify_execution_record(initial, {**record, "steps": steps})["status"], "FAIL")
        with self.assertRaises(ValueError):
            replay_execution(initial, steps)

    def test_valve_inputs_on_non_valve_step_fail(self) -> None:
        initial, record, final = self.con_record()
        for fields in (
            {"tension": "high", "metabolic_budget": 5.0},
            {"tension": 10.0, "metabolic_budget": -5.0},
            {"tension": 10.0},
            {"metabolic_budget": 5.0},
            {"tension": True, "metabolic_budget": 5.0},
            {"tension": float("nan"), "metabolic_budget": 5.0},
        ):
            with self.subTest(fields=fields):
                steps = [dict(record["steps"][0], **fields)]
                res = verify_execution(initial, steps, final)
                self.assertEqual(res["status"], "FAIL")
                self.assertEqual(res["first_failing_step"], 1)
                self.assertEqual(
                    verify_execution_record(initial, {**record, "steps": steps})["status"], "FAIL"
                )
                with self.assertRaises(ValueError):
                    replay_execution(initial, steps)

    def test_valid_valve_record_still_verifies(self) -> None:
        vm, v, c = pair(FlatCombinatorVM.VLV, FlatCombinatorVM.CON)
        initial = vm.snapshot_initial_graph()
        self.assertEqual(vm.normalize(tension=10.0, metabolic_budget=5.0), 1)
        record = vm.compute_execution_commitment()
        self.assertEqual(record["steps"][0]["tension"], 10.0)
        self.assertEqual(verify_execution_record(initial, record)["status"], "PASS")
        self.assertEqual(
            verify_execution(initial, record["steps"], serialize_graph_bcp(vm))["status"], "PASS"
        )
        # A different valve input is a different execution. The record hash
        # binds the recorded inputs, so the forged record fails.
        forged = [dict(record["steps"][0], tension=11.0)]
        self.assertEqual(
            verify_execution_record(initial, {**record, "steps": forged})["status"], "FAIL"
        )

    def test_verify_record_bad_containers_return_fail(self) -> None:
        initial, record, _final = self.con_record()
        for bad_record in (None, [], "record"):
            with self.subTest(record=bad_record):
                self.assertEqual(verify_execution_record(initial, bad_record)["status"], "FAIL")
        for bad_initial in (None, "abc", 12):
            with self.subTest(initial=bad_initial):
                self.assertEqual(verify_execution_record(bad_initial, record)["status"], "FAIL")

    def test_verify_execution_strict_and_final_types(self) -> None:
        initial, record, final = self.con_record()
        for strict in ("false", 0, 1, None):
            with self.subTest(strict=strict):
                res = verify_execution(initial, record["steps"], final, strict=strict)
                self.assertEqual(res["status"], "FAIL")
                self.assertIn("strict", res["reasons"][0])
        res = verify_execution(initial, record["steps"], "abc")
        self.assertEqual(res["status"], "FAIL")
        self.assertIn("final_bcp must be bytes", res["reasons"][0])

    def test_normalize_rejects_bad_arguments_before_reducing(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        with self.assertRaises(ValueError):
            vm.normalize(max_steps=-1)
        with self.assertRaises(TypeError):
            vm.normalize(bogus=1)
        with self.assertRaises(ValueError):
            vm.normalize(tension="high")
        self.assertEqual(vm.live_nodes(), [a, b])
        self.assertEqual(vm.reductions, 0)
        empty = FlatCombinatorVM(capacity=4)
        with self.assertRaises(TypeError):
            empty.normalize(bogus=1)
        with self.assertRaises(ValueError):
            empty.normalize(metabolic_budget=None)

    def test_interact_checks_valve_inputs_on_every_pair(self) -> None:
        vm, a, b = pair(FlatCombinatorVM.CON, FlatCombinatorVM.CON)
        with self.assertRaises(ValueError):
            vm.interact(a, b, tension="high")
        with self.assertRaises(ValueError):
            vm.interact(a, b, metabolic_budget=None)
        self.assertEqual(vm.live_nodes(), [a, b])
        self.assertIn("ANNIHILATE", vm.interact(a, b, tension=10.0, metabolic_budget=5.0))
        self.assertNotIn("tension", vm.trace_log[0])


if __name__ == "__main__":
    unittest.main()
