#!/usr/bin/env python3
"""Differential test: the C3 reducer against Paper 2's reference semantics.

The oracle is `papers/02-checkable-computation/reference.py`, a port-indexed
model written independently of the VM. Paper 2 found the version 1 reducer
disagreed with it on loops through the active pair (#66) and on nets whose
storage was ambiguous (#52). Here random closed nets, including self-loops and
multiple wires between two agents, are reduced step for step in both, in a
random order of active pairs, and must stay identical under the slot mapping.
"""

import importlib.util
import random
import re
import sys
import unittest
from pathlib import Path

from weft.runtime.ic import FlatCombinatorVM, serialize_graph_bcp, deserialize_graph_bcp, verify_execution_record

ROOT = Path(__file__).resolve().parents[3]
REFERENCE = ROOT / "papers" / "02-checkable-computation" / "reference.py"


def load_reference():
    spec = importlib.util.spec_from_file_location("weft_paper2_reference", REFERENCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while it loads
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(REFERENCE.exists(), "Paper 2 reference semantics not present")
class TestAgainstReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = load_reference()

    def to_vm(self, net):
        vm = FlatCombinatorVM(capacity=4096)
        slot = {a: vm.alloc_node(net.kind[a], aux_tag=net.label[a]) for a in sorted(net.kind)}
        for (a, i), (b, j) in net.wire.items():
            if (a, i) < (b, j):
                vm.connect_ports(slot[a], i, slot[b], j)
        return vm, slot

    def assert_same(self, net, vm, slot):
        self.assertEqual(sorted(slot[a] for a in net.kind), vm.live_nodes())
        for a in net.kind:
            self.assertEqual(int(vm.tags[slot[a]]), net.kind[a])
            self.assertEqual(int(vm.aux_tags[slot[a]]), net.label[a])
        for (a, i), (b, j) in net.wire.items():
            self.assertEqual(vm.peer(slot[a], i), (slot[b], j), f"wire ({a},{i})-({b},{j})")
        vm.check_net()

    def run_differential(self, net, rng, max_steps=40):
        vm, slot = self.to_vm(net)
        initial = vm.snapshot_initial_graph()
        for _ in range(max_steps):
            pairs = net.active_pairs()
            if not pairs:
                break
            a, b = rng.choice(pairs)
            if rng.random() < 0.5:
                a, b = b, a
            before = set(net.kind)
            net.reduce(a, b)
            op = vm.interact(slot[a], slot[b])
            new_agents = sorted(set(net.kind) - before)
            new_slots = [int(x) for x in re.findall(r"\d+", op.split("(", 1)[1])] if op.startswith(("COMMUTE", "ERA_PROP")) else []
            self.assertEqual(len(new_agents), len(new_slots), op)
            del slot[a], slot[b]
            slot.update(zip(new_agents, new_slots))
            self.assert_same(net, vm, slot)
        record = vm.compute_execution_commitment()
        self.assertEqual(verify_execution_record(initial, record)["status"], "PASS")
        final = serialize_graph_bcp(vm)
        self.assertEqual(serialize_graph_bcp(deserialize_graph_bcp(final)), final)
        return vm.reductions

    def test_loop_back_corpus(self):
        """The six loop-back cases from #66, built directly."""
        R = self.ref
        cases = []
        # ERA-DUP, DUP aux ports looped together
        n = R.Net(); e, d = n.add(R.ERA), n.add(R.DUP, 1)
        n.link((e, 0), (d, 0)); n.link((d, 1), (d, 2)); cases.append(n)
        # CON-DUP, CON aux looped
        n = R.Net(); c, d = n.add(R.CON), n.add(R.DUP, 1); x = n.add(R.ERA); y = n.add(R.ERA)
        n.link((c, 0), (d, 0)); n.link((c, 1), (c, 2)); n.link((d, 1), (x, 0)); n.link((d, 2), (y, 0)); cases.append(n)
        # CON-DUP, one aux wire across the pair
        n = R.Net(); c, d = n.add(R.CON), n.add(R.DUP, 1); x = n.add(R.ERA); y = n.add(R.ERA)
        n.link((c, 0), (d, 0)); n.link((c, 1), (d, 2)); n.link((c, 2), (x, 0)); n.link((d, 1), (y, 0)); cases.append(n)
        # CON-CON loops on both, parallel and crossed across
        for wiring in ([((0, 1), (0, 2)), ((1, 1), (1, 2))], [((0, 1), (1, 1)), ((0, 2), (1, 2))],
                       [((0, 1), (1, 2)), ((0, 2), (1, 1))]):
            n = R.Net(); a, b = n.add(R.CON), n.add(R.CON); n.link((a, 0), (b, 0))
            for p, q in wiring:
                n.link(p, q)
            cases.append(n)
        for i, net in enumerate(cases):
            with self.subTest(case=i):
                net.check()
                self.run_differential(net, random.Random(i))

    def test_random_nets_with_loops_and_multi_edges(self):
        rng = random.Random(20261109)
        steps = 0
        for trial in range(300):
            net = self.ref.random_closed_net(rng, rng.randint(2, 14), simple=False,
                                             kinds=(self.ref.CON, self.ref.DUP, self.ref.ERA, self.ref.SUP),
                                             weights=(4, 4, 2, 1))
            with self.subTest(trial=trial):
                steps += self.run_differential(net, random.Random(trial))
        self.assertGreater(steps, 1000)


@unittest.skipUnless(REFERENCE.exists(), "Paper 2 reference semantics not present")
class TestReferenceConstruction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = load_reference()

    def test_add_rejects_unknown_kind_and_bad_label(self):
        R = self.ref
        for kind, label in [(99, 0), ("CON", 0), (True, 0), (1.0, 0),
                            (R.CON, "x"), (R.CON, True), (R.CON, 1.5)]:
            with self.subTest(kind=kind, label=label):
                net = R.Net()
                with self.assertRaises(ValueError):
                    net.add(kind, label)
                self.assertEqual(net.kind, {})

    def test_negative_label_is_a_real_net(self):
        # The VM aux tag is signed, and from_vm in experiments.py copies it
        # into the label. Rejecting it changed the E5 fuzz count.
        R = self.ref
        net = R.Net()
        a, b = net.add(R.DUP, -3), net.add(R.DUP, -3)
        net.link((a, 0), (b, 0))
        for x in (a, b):
            for i in (1, 2):
                e = net.add(R.ERA)
                net.link((x, i), (e, 0))
        net.check()
        self.assertEqual(net.reduce(a, b), "ANNIHILATE")

    def test_add_never_reuses_a_live_agent_id(self):
        R = self.ref
        net = R.Net({0: R.ERA}, {0: 0}, {}, 0)
        self.assertEqual(net.add(R.CON), 1)
        self.assertEqual(net.kind[0], R.ERA)

    def test_link_rejects_bad_ports_and_relinking(self):
        R = self.ref
        net = R.Net()
        a, b, c = net.add(R.CON), net.add(R.CON), net.add(R.ERA)
        net.link((a, 0), (b, 0))
        for p, q in [((a, 0), (c, 0)), ((c, 0), (b, 0)), ((999, 0), (c, 0)),
                     ((c, 1), (a, 1)), ((a, 5), (c, 0)), ("x", "y"),
                     ((a, True), (c, 0)), ([a, 1], (c, 0)), ((a, 1), (a, 1))]:
            with self.subTest(p=p, q=q):
                with self.assertRaises(ValueError):
                    net.link(p, q)
        self.assertEqual(net.wire, {(a, 0): (b, 0), (b, 0): (a, 0)})

    def test_check_rejects_hand_built_invalid_nets(self):
        R = self.ref
        bool_kind = R.Net({0: True, 1: R.ERA}, {0: 0, 1: 0},
                          {(0, 0): (1, 0), (1, 0): (0, 0), (0, 1): (0, 2), (0, 2): (0, 1)}, 2)
        missing_label = R.Net({0: R.ERA, 1: R.ERA}, {0: 0},
                              {(0, 0): (1, 0), (1, 0): (0, 0)}, 2)
        bad_endpoint = R.Net({0: R.ERA, 1: R.ERA}, {0: 0, 1: 0},
                             {(0, 0): (1, 1), (1, 0): (0, 0)}, 2)
        for net in (bool_kind, missing_label, bad_endpoint):
            with self.assertRaises(ValueError):
                net.check()

    def test_active_pairs_on_open_net_is_a_clear_error(self):
        net = self.ref.Net()
        net.add(self.ref.ERA)
        with self.assertRaisesRegex(ValueError, "closed net"):
            net.active_pairs()

    def test_random_closed_net_rejects_bad_arguments(self):
        R = self.ref
        cases = [dict(n_agents=True), dict(n_agents=0), dict(n_agents=2.5),
                 dict(n_agents=4, simple="false"), dict(n_agents=4, labels=0),
                 dict(n_agents=4, labels=True), dict(n_agents=4, max_tries=0),
                 dict(n_agents=4, kinds=(), weights=()),
                 dict(n_agents=4, kinds=(99,), weights=(1,)),
                 dict(n_agents=4, kinds=(R.CON, R.CON), weights=(1, 1)),
                 dict(n_agents=4, weights=(1,)),
                 dict(n_agents=4, weights=(4, 4, -1)),
                 dict(n_agents=4, weights=(0, 0, 0)),
                 dict(n_agents=4, weights=(4, 4, float("nan")))]
        for kwargs in cases:
            kwargs.setdefault("simple", True)
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    R.random_closed_net(random.Random(1), **kwargs)

    def con_pair(self):
        R = self.ref
        net = R.Net()
        a, b = net.add(R.CON), net.add(R.CON)
        net.link((a, 0), (b, 0))
        net.link((a, 1), (b, 1))
        net.link((a, 2), (b, 2))
        return net

    def test_reading_a_malformed_net_is_a_clear_error(self):
        R = self.ref
        cases = []
        net = self.con_pair(); net.wire[(0, 0)] = (99, 0); cases.append(net)
        net = self.con_pair(); net.wire[(0, 0)] = (1, 0.0); cases.append(net)
        net = self.con_pair(); net.wire[(0, 0)] = (1, False); cases.append(net)
        net = self.con_pair(); del net.label[0]; cases.append(net)
        net = self.con_pair(); net.kind[0] = 99; cases.append(net)
        net = self.con_pair(); net.kind["x"] = R.ERA; net.label["x"] = 0; cases.append(net)
        for net in cases:
            with self.subTest(kind=net.kind, wire=net.wire):
                with self.assertRaises(ValueError):
                    net.active_pairs()
                with self.assertRaises(ValueError):
                    R.is_simple(net)
        with self.assertRaises(ValueError):
            R.is_simple(None)
        partial = R.Net()
        a, b = partial.add(R.CON), partial.add(R.CON)
        partial.link((a, 0), (b, 0))
        with self.assertRaisesRegex(ValueError, "closed net"):
            R.is_simple(partial)

    def test_reduce_checks_before_rewriting(self):
        R = self.ref
        net = self.con_pair()
        net.wire[(0, 1)] = (99, 1)
        before = (dict(net.kind), dict(net.label), dict(net.wire))
        with self.assertRaises(ValueError):
            net.reduce(0, 1)
        self.assertEqual((net.kind, net.label, net.wire), before)
        net = self.con_pair()
        del net.wire[(1, 1)]
        with self.assertRaises(ValueError):
            net.reduce(0, 1)
        net = self.con_pair()
        del net.label[0]
        with self.assertRaises(ValueError):
            net.reduce(0, 1)

    def test_check_rejects_bad_containers_and_next_id(self):
        R = self.ref
        for net in (R.Net(kind=[]), R.Net(label=[]), R.Net(wire=[]),
                    R.Net(_next="x"), R.Net(_next=True), R.Net(_next=-1)):
            with self.subTest(net=net):
                with self.assertRaises(ValueError):
                    net.check()
                with self.assertRaises(ValueError):
                    net.copy()
        with self.assertRaises(ValueError):
            R.Net(kind=[]).add(R.ERA)
        net = R.Net({0: R.ERA, 1: R.ERA}, {0: 0, 1: 0}, [], 2)
        with self.assertRaises(ValueError):
            net.link((0, 0), (1, 0))
        # An empty net with a sound next id still checks clean.
        R.Net().check()
        self.assertEqual(R.Net().active_pairs(), [])
        self.assertTrue(R.is_simple(R.Net()))

    def test_random_closed_net_rejects_bad_rng_and_weight_total(self):
        R = self.ref
        for rng in (None, object()):
            with self.assertRaises(ValueError):
                R.random_closed_net(rng, 4, False)
        with self.assertRaises(ValueError):
            R.random_closed_net(random.Random(1), 4, False,
                                kinds=(R.CON, R.ERA), weights=(1e308, 1e308))

    def test_valid_nets_are_unchanged(self):
        R = self.ref
        for seed in range(20):
            net = R.random_closed_net(random.Random(seed), 8, simple=False,
                                      kinds=(R.CON, R.DUP, R.ERA, R.SUP),
                                      weights=(4, 4, 2, 1))
            net.check()
            self.assertTrue(net.active_pairs())


if __name__ == "__main__":
    unittest.main()
