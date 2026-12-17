"""Storage and failure contracts for C3: BCP version 2 and failed reductions (#43, #52)."""

import copy
import math
import struct
import unittest
from unittest.mock import patch

import numpy as np

from weft.runtime.ic import FlatCombinatorVM, deserialize_graph_bcp, serialize_graph_bcp
from weft.runtime.ic.bcp_codec import pack_peer_ports, unpack_peer_ports, validate_port_graph

OPEN = 0b111111  # all three ports open


def peers(p0=3, p1=3, p2=3):
    return p0 | (p1 << 2) | (p2 << 4)


def packet(capacity, records=(), *, flags=0, version=2):
    """Build wire fixtures independently of the serializer under test.

    A record is (slot, tag, peer_byte, label, p0, p1, p2).
    """
    header = struct.pack("<4sBBHI", b"WEFT", version, flags, len(records), capacity)
    return header + b"".join(struct.pack("<IBBhiii", *record) for record in records)


class TestBCPStorageContract(unittest.TestCase):
    def test_small_empty_full_and_sparse_arenas_roundtrip_exactly(self):
        fixtures = [
            packet(0),
            packet(1),
            packet(1, [(0, 0, OPEN, 0, -1, -1, -1)]),
            # CON.0 - DUP(7).0, everything else open
            packet(2, [(0, 1, peers(0), 0, 1, -1, -1), (1, 2, peers(0), 7, 0, -1, -1)]),
            # sparse slots, extreme labels, CON.1 - SUP.2
            packet(5, [(1, 1, peers(3, 2), -32768, -1, 4, -1), (4, 5, peers(3, 3, 1), 32767, -1, -1, 1)]),
            # a self-loop: CON aux 1 - aux 2
            packet(1, [(0, 1, peers(3, 2, 1), 0, -1, 0, 0)]),
        ]
        for blob in fixtures:
            with self.subTest(blob=blob.hex()):
                restored = deserialize_graph_bcp(blob)
                self.assertEqual(restored.capacity, struct.unpack_from("<I", blob, 8)[0])
                self.assertEqual(serialize_graph_bcp(restored), blob)

    def test_malformed_packets_are_rejected_before_arena_allocation(self):
        node = (0, 1, OPEN, 0, -1, -1, -1)
        fixtures = {
            "short_header": b"WEFT",
            "bad_magic": b"NOPE" + packet(2)[4:],
            "bad_version": b"WEFT\x03" + packet(2)[5:],
            "flags": packet(2, [node], flags=1),
            "count_exceeds_capacity": packet(0, [node]),
            "oversized_arena": packet(0xFFFFFFFF),
            "duplicate_slot": packet(2, [node, node]),
            "unordered_slots": packet(2, [(1, *node[1:]), node]),
            "slot_out_of_bounds": packet(2, [(2, *node[1:])]),
            "unknown_tag": packet(2, [(0, 6, *node[2:])]),
            "free_tag": packet(2, [(0, 255, *node[2:])]),
            "peer_byte_high_bits": packet(2, [(0, 1, OPEN | 0x40, 0, -1, -1, -1)]),
            "negative_port": packet(2, [(0, 1, OPEN, 0, -2, -1, -1)]),
            "port_at_capacity": packet(2, [(0, 1, peers(0), 0, 2, -1, -1)]),
            "half_open_port": packet(2, [(0, 1, peers(0), 0, -1, -1, -1)]),
            "wired_to_free_slot": packet(2, [(0, 1, peers(0), 0, 1, -1, -1)]),
            "not_reciprocal": packet(2, [(0, 1, peers(0), 0, 1, -1, -1), (1, 1, OPEN, 0, -1, -1, -1)]),
            "wrong_peer_port": packet(2, [(0, 1, peers(1), 0, 1, -1, -1), (1, 1, peers(0), 0, 0, -1, -1)]),
            "wired_to_itself": packet(1, [(0, 1, peers(3, 1), 0, -1, 0, -1)]),
            "beyond_arity": packet(2, [(0, 0, peers(3, 0), 0, -1, 1, -1), (1, 1, peers(1), 0, 0, -1, -1)]),
            "v1_reserved_byte": packet(2, [(0, 1, 1, 0, -1, -1, -1)], version=1),
            "v1_ambiguous_double_wire": packet(
                2, [(0, 1, 0, 0, -1, 1, 1), (1, 1, 0, 0, -1, 0, 0)], version=1),
            "truncated_record": packet(2, [node])[:-1],
            "extra_bytes": packet(2, [node]) + b"\0",
        }
        for name, blob in fixtures.items():
            with self.subTest(name=name), patch("weft.runtime.ic.ic_vm.FlatCombinatorVM") as arena:
                with self.assertRaises(ValueError):
                    deserialize_graph_bcp(blob)
                arena.assert_not_called()

    def test_version_1_decodes_where_peer_ports_are_unambiguous(self):
        # CON aux 2 points back at the CON itself, but no other port of it answers.
        v1 = packet(3, [(0, 1, 0, 0, 1, 2, 0), (1, 2, 0, 4, 0, -1, -1), (2, 0, 0, 0, 0, -1, -1)], version=1)
        with self.assertRaises(ValueError):
            deserialize_graph_bcp(v1)
        v1 = packet(3, [(0, 1, 0, 0, 1, 2, -1), (1, 2, 0, 4, 0, -1, -1), (2, 0, 0, 0, 0, -1, -1)], version=1)
        vm = deserialize_graph_bcp(v1)
        self.assertEqual(vm.peer(0, 1), (2, 0))
        self.assertEqual(vm.peer(1, 0), (0, 0))
        reencoded = serialize_graph_bcp(vm)
        self.assertEqual(reencoded[4], 2)
        self.assertEqual(serialize_graph_bcp(deserialize_graph_bcp(reencoded)), reencoded)
        # A self-loop is unambiguous in v1: the other aux port of the same node.
        vm = deserialize_graph_bcp(packet(1, [(0, 1, 0, 0, -1, 0, 0)], version=1))
        self.assertEqual(vm.peer(0, 1), (0, 2))

    def test_decode_resource_limit_is_explicit_and_configurable(self):
        blob = packet(4)
        with self.assertRaisesRegex(ValueError, "capacity"):
            deserialize_graph_bcp(blob, max_capacity=3)
        self.assertEqual(deserialize_graph_bcp(blob, max_capacity=4).capacity, 4)

    def test_capacity_arguments_reject_bool_float_and_string(self):
        # bool is a subclass of int: False acted as a 0 limit, True as 1.
        for blob, limit in ((packet(0), False), (packet(1), True)):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "max_capacity"):
                    deserialize_graph_bcp(blob, max_capacity=limit)
        self.assertEqual(deserialize_graph_bcp(packet(0), max_capacity=0).capacity, 0)
        self.assertEqual(deserialize_graph_bcp(packet(1), max_capacity=1).capacity, 1)
        # The VM read capacity with int(): True gave 1, 0.9 gave 0, "8" gave 8.
        for capacity in (True, False, 0.9, 1.9, "8", -1, None):
            with self.subTest(capacity=capacity):
                with self.assertRaisesRegex(ValueError, "capacity"):
                    FlatCombinatorVM(capacity=capacity)
        self.assertEqual(FlatCombinatorVM(capacity=0).capacity, 0)
        self.assertEqual(FlatCombinatorVM(capacity=np.int64(8)).capacity, 8)

    def test_serializer_rejects_malformed_storage(self):
        vm = FlatCombinatorVM(capacity=2)
        a = vm.alloc_node(vm.CON)
        vm.ports[a, 1] = 2
        vm.peer_ports[a, 1] = 0
        with self.assertRaisesRegex(ValueError, "port"):
            serialize_graph_bcp(vm)
        vm.ports[a, 1] = 1
        with self.assertRaisesRegex(ValueError, "free"):
            serialize_graph_bcp(vm)

    def test_serializer_rejects_unrepresentable_active_count(self):
        vm = FlatCombinatorVM(capacity=65536)
        vm.tags[:] = vm.CON
        with self.assertRaisesRegex(ValueError, "count"):
            serialize_graph_bcp(vm)


class TestReductionFailureContract(unittest.TestCase):
    @staticmethod
    def state(vm):
        return (
            vm.tags.copy(), vm.aux_tags.copy(), vm.ports.copy(), vm.peer_ports.copy(),
            vm.reductions, copy.deepcopy(vm.trace_log), vm._initial_bcp,
        )

    def assert_state_equal(self, vm, before):
        after = self.state(vm)
        for expected, actual in zip(before[:4], after[:4]):
            np.testing.assert_array_equal(actual, expected)
        self.assertEqual(after[4:], before[4:])

    def test_all_allocating_rules_preserve_state_on_exhaustion(self):
        cases = [
            (FlatCombinatorVM.CON, FlatCombinatorVM.DUP, 5, 22.0, 100.0),
            (FlatCombinatorVM.ERA, FlatCombinatorVM.CON, 3, 22.0, 100.0),
            (FlatCombinatorVM.VLV, FlatCombinatorVM.CON, 2, 92.5, 100.0),
            (FlatCombinatorVM.VLV, FlatCombinatorVM.CON, 2, 22.0, 0.0),
        ]
        for ta, tb, capacity, tension, budget in cases:
            for snapshot_first in (False, True):
                with self.subTest(tags=(ta, tb), capacity=capacity, budget=budget, snapshot=snapshot_first):
                    vm = FlatCombinatorVM(capacity=capacity)
                    a, b = vm.alloc_node(ta), vm.alloc_node(tb)
                    vm.connect_ports(a, 0, b, 0)
                    if snapshot_first:
                        vm.snapshot_initial_graph()
                    before = self.state(vm)
                    with self.assertRaises(MemoryError):
                        vm.interact(a, b, tension=tension, metabolic_budget=budget)
                    self.assert_state_equal(vm, before)

    def test_exact_available_capacity_commits_one_transition(self):
        vm = FlatCombinatorVM(capacity=6)
        a, b = vm.alloc_node(vm.CON), vm.alloc_node(vm.DUP)
        vm.connect_ports(a, 0, b, 0)
        self.assertTrue(vm.interact(a, b).startswith("COMMUTE"))
        self.assertEqual(vm.reductions, 1)
        self.assertEqual(len(vm.trace_log), 1)
        self.assertEqual(int(np.count_nonzero(vm.tags != vm.FREE)), 4)
        self.assertEqual(serialize_graph_bcp(deserialize_graph_bcp(serialize_graph_bcp(vm))), serialize_graph_bcp(vm))

    def test_exhaustion_preserves_an_existing_execution_history(self):
        vm = FlatCombinatorVM(capacity=6)
        first, second = vm.alloc_node(vm.CON), vm.alloc_node(vm.CON)
        vm.connect_ports(first, 0, second, 0)
        a, b = vm.alloc_node(vm.CON), vm.alloc_node(vm.DUP)
        vm.connect_ports(a, 0, b, 0)
        vm.alloc_node(vm.CON)
        vm.alloc_node(vm.CON)
        vm.interact(first, second)  # frees two slots; commutation needs four
        before = self.state(vm)
        with self.assertRaises(MemoryError):
            vm.interact(a, b)
        self.assert_state_equal(vm, before)

    def test_nonfinite_valve_inputs_are_rejected_without_a_transition(self):
        for field in ("tension", "metabolic_budget"):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(field=field, value=value):
                    vm = FlatCombinatorVM(capacity=4)
                    a, b = vm.alloc_node(vm.VLV), vm.alloc_node(vm.CON)
                    vm.connect_ports(a, 0, b, 0)
                    before = self.state(vm)
                    with self.assertRaises(ValueError):
                        vm.interact(a, b, **{field: value})
                    self.assert_state_equal(vm, before)

    def test_non_real_valve_inputs_are_rejected_without_a_transition(self):
        for field in ("tension", "metabolic_budget"):
            for value in (True, False, "22", None, 22 + 0j, 10**400):
                with self.subTest(field=field, value=repr(value)):
                    vm = FlatCombinatorVM(capacity=4)
                    a, b = vm.alloc_node(vm.VLV), vm.alloc_node(vm.CON)
                    vm.connect_ports(a, 0, b, 0)
                    before = self.state(vm)
                    with self.assertRaises(ValueError):
                        vm.interact(a, b, **{field: value})
                    self.assert_state_equal(vm, before)

    def test_integer_and_numpy_valve_inputs_keep_working(self):
        vm = FlatCombinatorVM(capacity=4)
        a, b = vm.alloc_node(vm.VLV), vm.alloc_node(vm.CON)
        vm.connect_ports(a, 0, b, 0)
        self.assertEqual(
            vm.interact(a, b, tension=np.float64(22), metabolic_budget=np.int64(50)),
            "VLV_PASS",
        )
        self.assertEqual(vm.trace_log[-1]["tension"], 22.0)
        self.assertEqual(vm.trace_log[-1]["metabolic_budget"], 50.0)

    def test_finite_valve_budget_and_tension_boundary_preserve_current_policy(self):
        for tension, budget, expected in (
            (85.0, 0.001, "VLV_PASS"),
            (85.000001, 1.0, "VLV_EXCISE_TO_FRC"),
            (22.0, 0.0, "VLV_EXCISE_TO_FRC"),
            (22.0, -1.0, "VLV_EXCISE_TO_FRC"),
        ):
            with self.subTest(tension=tension, budget=budget):
                vm = FlatCombinatorVM(capacity=3)
                a, b = vm.alloc_node(vm.VLV), vm.alloc_node(vm.CON)
                vm.connect_ports(a, 0, b, 0)
                self.assertEqual(vm.interact(a, b, tension=tension, metabolic_budget=budget), expected)
                self.assertEqual(vm.trace_log[-1]["tension"], tension)
                self.assertEqual(vm.trace_log[-1]["metabolic_budget"], budget)


class TestBCPHelperBoundary(unittest.TestCase):
    def test_pack_peer_ports_requires_three_peer_values(self):
        self.assertEqual(pack_peer_ports([-1, -1, -1]), OPEN)
        self.assertEqual(pack_peer_ports((0, 1, 2)), 0b100100)
        self.assertEqual(pack_peer_ports(iter([2, -1, 0])), 0b001110)
        self.assertEqual(pack_peer_ports([np.int64(1), -1, -1]), peers(1))
        for bad in ([], [0], [0, 1], [0, 1, 2, 0], [3, -1, -1], [4, -1, -1],
                    [-2, -1, -1], ["1", -1, -1], [1.9, -1, -1], [True, -1, -1],
                    [None, -1, -1], "012", 123, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    pack_peer_ports(bad)

    def test_unpack_peer_ports_requires_a_six_bit_byte(self):
        self.assertEqual(unpack_peer_ports(OPEN), [-1, -1, -1])
        self.assertEqual(unpack_peer_ports(0b100100), [0, 1, 2])
        self.assertEqual(unpack_peer_ports(np.int64(0)), [0, 0, 0])
        for bad in (64, 255, -1, True, 1.0, "1", None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    unpack_peer_ports(bad)
        for byte in range(64):
            self.assertEqual(pack_peer_ports(unpack_peer_ports(byte)), byte)

    def test_validate_port_graph_requires_well_formed_rows(self):
        good = [(0, 1, [1, -1, -1], [0, -1, -1]),
                (1, 1, [0, -1, -1], [0, -1, -1])]
        validate_port_graph(good, 2)
        validate_port_graph(iter(good), np.int64(2))
        validate_port_graph([], 0)
        bad_cases = [
            ([(0, 0, [1, -1, -1], [0, -1, -1]),
              (0, 0, [-1, -1, -1], [-1, -1, -1])], 2),  # duplicate slot hides bad row
            ([(5, 0, [-1, -1, -1], [-1, -1, -1])], 2),  # slot beyond capacity
            ([(-1, 0, [-1, -1, -1], [-1, -1, -1])], 2),  # negative slot
            ([(True, True, [-1, -1, -1], [-1, -1, -1])], 2),  # bool slot and tag
            ([(0, 9, [-1, -1, -1], [-1, -1, -1])], 1),  # unknown tag
            ([(0, 1, ["1", -1, -1], ["0", -1, -1]),
              (1, 1, ["0", -1, -1], ["0", -1, -1])], 2),  # string ports
            ([(0, 1, [1.9, -1, -1], [0.9, -1, -1]),
              (1, 1, [0.9, -1, -1], [0.9, -1, -1])], 2),  # float ports
            ([(0, 0, [-1, -1, -1, 99], [-1, -1, -1, 99])], 1),  # fourth port
            ([(0, 0, [-1], [-1])], 1),  # short port lists
            ([(0, 0, [-1, -1, -1])], 1),  # short row
            ("abc", 2),
            (123, 2),
            (good, "2"),
            (good, 2.5),
            (good, True),
            ([], -1),
        ]
        for nodes, capacity in bad_cases:
            with self.subTest(nodes=nodes, capacity=capacity):
                with self.assertRaises(ValueError):
                    validate_port_graph(nodes, capacity)

    def test_deserialize_requires_a_bytes_like_packet(self):
        empty = packet(0)
        self.assertEqual(deserialize_graph_bcp(empty).capacity, 0)
        self.assertEqual(deserialize_graph_bcp(bytearray(empty)).capacity, 0)
        self.assertEqual(deserialize_graph_bcp(memoryview(empty)).capacity, 0)
        for bad in ("WEFT........", 123, None, [1, 2, 3]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    deserialize_graph_bcp(bad)


if __name__ == "__main__":
    unittest.main()
