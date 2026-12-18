#!/usr/bin/env python3
"""Boundary tests for the paper experiment checks (issue #382).

Both papers/*/experiments.py scripts compare recomputed results with the
committed results.json. Counts and booleans must match exactly, floats keep
their tolerance, a bad baseline fails before any experiment runs, and an
unknown argument writes nothing. The torch, numpy, and weft imports are
stubbed, so this file needs only the standard library.
"""
import copy
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PAPER1 = ROOT / "papers" / "01-models-as-cells" / "experiments.py"
PAPER2 = ROOT / "papers" / "02-checkable-computation" / "experiments.py"


def _stub(name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def load_experiments():
    """Import both experiments modules with their heavy imports stubbed."""
    torch = _stub("torch")
    torch.device = lambda name="cpu": name
    torch.backends = types.SimpleNamespace()
    _stub("numpy", __version__="0")
    _stub("weft")
    _stub("weft.runtime")
    _stub("weft.runtime.plasm")
    _stub("weft.runtime.plasm.plasm")
    _stub(
        "weft.runtime.invariants",
        R_INVARIANT=0,
        TENSION_MAX=0,
        load_conformance_vectors=lambda *a, **k: None,
        verify_weight_update_safety_ex=lambda *a, **k: None,
    )
    _stub("weft.runtime.telemetry")
    _stub("weft.runtime.telemetry.frame64", FRAME64_STRUCT=None)
    _stub(
        "weft.runtime.telemetry.sym2p_codec",
        encode_sym2p_line=lambda *a, **k: None,
        parse_sym2p_line=lambda *a, **k: None,
    )
    _stub("studied_c3")
    _stub("studied_c3.ic_vm", FlatCombinatorVM=object)
    _stub(
        "studied_c3.bcp_codec",
        deserialize_graph_bcp=lambda *a, **k: None,
        serialize_graph_bcp=lambda *a, **k: None,
    )
    _stub(
        "reference",
        ARITY={},
        CON=0,
        DUP=1,
        ERA=2,
        SUP=3,
        Net=object,
        canonical_key=lambda *a, **k: None,
        is_simple=lambda *a, **k: None,
        isomorphism=lambda *a, **k: None,
        random_closed_net=lambda *a, **k: None,
    )
    modules = []
    for name, path in (("paper1_experiments", PAPER1), ("paper2_experiments", PAPER2)):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules.append(module)
    return modules


PAPER1_MOD, PAPER2_MOD = load_experiments()


class CompareBoundary(unittest.TestCase):
    def test_counts_are_exact(self):
        self.assertEqual(PAPER1_MOD.compare({"arena_bytes": 540688}, {"arena_bytes": 540688}), [])
        self.assertEqual(len(PAPER1_MOD.compare({"arena_bytes": 540688}, {"arena_bytes": 540640})), 1)
        self.assertEqual(len(PAPER1_MOD.compare({"cases": 10000}, {"cases": 10001})), 1)
        self.assertEqual(len(PAPER2_MOD.compare({"mutants": 20280}, {"mutants": 20281})), 1)
        self.assertEqual(len(PAPER2_MOD.compare({"n": 10**12}, {"n": 10**12 + 1})), 1)

    def test_booleans_match_only_booleans(self):
        for module in (PAPER1_MOD, PAPER2_MOD):
            self.assertEqual(module.compare({"all_pass": True}, {"all_pass": True}), [])
            self.assertEqual(len(module.compare({"all_pass": True}, {"all_pass": False})), 1)
            self.assertEqual(len(module.compare({"all_pass": True}, {"all_pass": 1})), 1)
            self.assertEqual(len(module.compare({"n": 1}, {"n": True})), 1)
            self.assertEqual(len(module.compare({"n": 0}, {"n": False})), 1)

    def test_floats_keep_their_tolerance(self):
        self.assertEqual(PAPER1_MOD.compare({"r": 1.0}, {"r": 1.00001}), [])
        self.assertEqual(len(PAPER1_MOD.compare({"r": 1.0}, {"r": 1.01})), 1)
        self.assertEqual(PAPER2_MOD.compare({"r": 1.0}, {"r": 1.0 + 5e-10}), [])
        self.assertEqual(len(PAPER2_MOD.compare({"r": 1.0}, {"r": 1.00001})), 1)
        for module in (PAPER1_MOD, PAPER2_MOD):
            self.assertEqual(module.compare({"r": 1}, {"r": 1.0}), [])
            self.assertEqual(len(module.compare({"r": 1}, {"r": 2.0})), 1)
            self.assertEqual(len(module.compare({"r": float("nan")}, {"r": float("nan")})), 1)

    def test_other_values_keep_current_behaviour(self):
        for module in (PAPER1_MOD, PAPER2_MOD):
            self.assertEqual(module.compare({"s": "ok", "k": None}, {"s": "ok", "k": None}), [])
            self.assertEqual(len(module.compare({"s": "1"}, {"s": 1})), 1)
            self.assertEqual(len(module.compare({"k": None}, {"k": 0})), 1)
            self.assertEqual(len(module.compare([1, 2], [1, 2, 3])), 1)
            self.assertEqual(len(module.compare({"a": 1}, {"a": 1, "b": 2})), 1)
            # Volatile keys are skipped at any depth. Pinned as current
            # behaviour; narrowing the skip needs a team decision (#382).
            self.assertEqual(module.compare({"a": {"environment": 1}}, {"a": {"environment": 2}}), [])
        self.assertEqual(PAPER1_MOD.compare({"elapsed_ms": 5}, {"elapsed_ms": 99999}), [])


class BaselineBoundary(unittest.TestCase):
    def load(self, module, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.json"
            if text is not None:
                path.write_text(text, encoding="utf-8")
            return module.load_baseline(path)

    def test_valid_baseline_loads(self):
        for module in (PAPER1_MOD, PAPER2_MOD):
            self.assertEqual(self.load(module, '{"a": 1, "b": [true, 1.5]}'), {"a": 1, "b": [True, 1.5]})

    def test_bad_baselines_name_the_problem(self):
        cases = [
            (None, "cannot be read"),
            ("{not json", "not valid JSON"),
            ("[1, 2]", "one JSON object"),
            ('{"a": 1, "a": 2}', "repeats the key"),
            ('{"a": {"b": 1, "b": 2}}', "repeats the key"),
            ('{"a": NaN}', "constant NaN"),
            ('{"a": Infinity}', "constant Infinity"),
            ('{"a": -Infinity}', "constant -Infinity"),
        ]
        for module in (PAPER1_MOD, PAPER2_MOD):
            for text, fragment in cases:
                with self.assertRaises(ValueError) as caught:
                    self.load(module, text)
                self.assertIn(fragment, str(caught.exception))

    def test_directory_baseline_names_the_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            for module in (PAPER1_MOD, PAPER2_MOD):
                with self.assertRaises(ValueError) as caught:
                    module.load_baseline(Path(tmp))
                self.assertIn("cannot be read", str(caught.exception))


class ArgumentBoundary(unittest.TestCase):
    def test_unknown_argument_exits_before_any_work(self):
        for module in (PAPER1_MOD, PAPER2_MOD):
            with mock.patch.object(sys, "argv", ["experiments.py", "--chek"]):
                with self.assertRaises(SystemExit) as caught:
                    module.main()
            self.assertEqual(caught.exception.code, 2)


class CommittedBaselines(unittest.TestCase):
    def test_committed_results_load_and_match_themselves(self):
        paper1 = PAPER1_MOD.load_baseline(ROOT / "papers" / "01-models-as-cells" / "results.json")
        paper2 = PAPER2_MOD.load_baseline(ROOT / "papers" / "02-checkable-computation" / "results.json")
        self.assertEqual(PAPER1_MOD.compare(copy.deepcopy(paper1), paper1), [])
        self.assertEqual(PAPER2_MOD.compare(copy.deepcopy(paper2), paper2), [])

    def test_changed_count_and_boolean_in_committed_shape_are_reported(self):
        paper1 = PAPER1_MOD.load_baseline(ROOT / "papers" / "01-models-as-cells" / "results.json")
        changed = copy.deepcopy(paper1)
        changed["e2_plasm_cycles"]["arena_bytes"] -= 48
        diffs = PAPER1_MOD.compare(changed, paper1)
        self.assertEqual(len(diffs), 1)
        self.assertIn("arena_bytes", diffs[0])
        changed = copy.deepcopy(paper1)
        changed["e1_compared_sizes"]["rows"][0]["gate_accepts"] = 1
        diffs = PAPER1_MOD.compare(changed, paper1)
        self.assertEqual(len(diffs), 1)
        self.assertIn("gate_accepts", diffs[0])


if __name__ == "__main__":
    unittest.main()
