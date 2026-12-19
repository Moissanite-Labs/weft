#!/usr/bin/env python3
"""Unit and tamper tests for MesaNet LDLT SPD guard, bimodal CG stagnation detector, and spectral cap."""

from __future__ import annotations

import contextlib
import copy
from fractions import Fraction
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

STUDY_DIR = Path(__file__).resolve().parent
if str(STUDY_DIR) not in sys.path:
    sys.path.insert(0, str(STUDY_DIR))

import mesanet_spd_cg_guard as guard  # noqa: E402


class TestMesaNetSpdCgGuard(unittest.TestCase):
    def assertGuardError(self, code: str, fn, *args, **kwargs) -> None:
        with self.assertRaises(guard.GuardViolationError) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code)

    def test_01_ast_purity_of_guard_and_tests(self) -> None:
        for fname in ("mesanet_spd_cg_guard.py", "test_mesanet_spd_cg_guard.py"):
            fpath = STUDY_DIR.joinpath(fname)
            src = guard.read_regular_utf8_nofollow(fpath)
            res = guard.check_pure_q_ast(src, fname)
            self.assertTrue(res["ast_clean"])
            self.assertGreater(res["ast_nodes_scanned"], 100)

        for bad_code, bad_src in (
            ("ERR_AST_BARE_ASSERT", "assert True\n"),
            ("ERR_AST_TRUE_DIV", "x = 1 / 2\n"),
            ("ERR_AST_POW", "x = 2 ** 3\n"),
            ("ERR_AST_FLOAT", "x = 0.5\n"),
            ("ERR_AST_BANNED_IMPORT", "import math\n"),
            ("ERR_AST_BANNED_NAME", "x = eval('1')\n"),
            ("ERR_AST_DUP_DEF", "def f():\n    return 1\ndef f():\n    return 2\n"),
        ):
            self.assertGuardError(bad_code, guard.check_pure_q_ast, bad_src, "bad.py")

    def test_02_exact_rational_helpers_and_ldlt_spd_guard(self) -> None:
        self.assertEqual(guard.pow_int(2, 10), 1024)
        self.assertEqual(guard.pow_int(3, 0), 1)
        self.assertGuardError("ERR_BAD_INT", guard.pow_int, True, 2)
        self.assertGuardError("ERR_BAD_EXP", guard.pow_int, 2, -1)
        self.assertEqual(guard.parse_q("-5/12"), Fraction(-5, 12))
        self.assertEqual(guard.q_to_str(Fraction(4, 8)), "1/2")
        self.assertGuardError("ERR_BAD_Q_STR", guard.parse_q, "3/0")
        self.assertGuardError("ERR_BAD_Q_STR", guard.parse_q, "3.5")
        self.assertGuardError("ERR_ZERO_DIV", guard.q_inv, guard.ZERO)

        # Valid SPD matrix: exact LDLT reconstruction A == L D L^T
        A = [
            [Fraction(5, 1), Fraction(2, 1), Fraction(1, 2)],
            [Fraction(2, 1), Fraction(4, 1), Fraction(1, 1)],
            [Fraction(1, 2), Fraction(1, 1), Fraction(3, 1)],
        ]
        L, D = guard.ldlt_decompose_q(A)
        self.assertTrue(all(d > guard.ZERO for d in D))
        n = len(A)
        for i in range(n):
            for j in range(n):
                reconstructed = sum((L[i][k] * D[k] * L[j][k] for k in range(n)), guard.ZERO)
                self.assertEqual(reconstructed, A[i][j])
        self.assertTrue(guard.ldlt_spd_guard(A))

        # Rejection controls: empty, non-square, non-symmetric, singular, indefinite
        self.assertGuardError("ERR_EMPTY_MATRIX", guard.ldlt_decompose_q, [])
        self.assertGuardError("ERR_NON_SQUARE", guard.ldlt_decompose_q, [[guard.ONE, guard.ZERO]])
        self.assertGuardError(
            "ERR_NON_SYMMETRIC",
            guard.ldlt_decompose_q,
            [[guard.TWO, guard.ONE], [guard.ZERO, guard.TWO]],
        )
        self.assertGuardError(
            "ERR_NON_SPD_PIVOT",
            guard.ldlt_decompose_q,
            [[guard.ONE, guard.TWO], [guard.TWO, Fraction(4, 1)]],
        )
        self.assertFalse(guard.ldlt_spd_guard([[guard.ONE, guard.TWO], [guard.TWO, guard.ONE]]))

    def test_03_exact_cg_termination_and_bimodal_adaptive_stopping(self) -> None:
        A = guard.diag_mat_q([guard.ONE, Fraction(10, 1), Fraction(100, 1), Fraction(1000, 1)])
        q = [guard.ONE, guard.ONE, guard.ONE, guard.ONE]
        res_k2 = guard.cg_solve_exact(A, q, max_steps=2)
        self.assertEqual(res_k2["steps"], 2)
        self.assertEqual(guard.q_to_str(res_k2["rel_sq"]), "272301183/226686622")

        res_full = guard.cg_solve_exact(A, q, max_steps=4)
        self.assertEqual(res_full["steps"], 4)
        self.assertEqual(res_full["r_final_sq"], guard.ZERO)
        self.assertEqual(guard.mat_vec_q(A, res_full["x"]), q)

        # Evaluate bimodal 16-head 32x32 helper directly
        tol_sq = Fraction(1, 100_000_000)
        d_fast = guard.diag_mat_q([guard.ONE] * 29 + [guard.TWO, Fraction(4, 1), Fraction(8, 1)])
        d_slow = guard.diag_mat_q([guard.ONE, guard.ONE] + [Fraction(i * i, 1) for i in range(2, 32)])
        q32 = [guard.ONE] * 32
        systems = [(d_fast, q32)] * 14 + [(d_slow, q32)] * 2
        bi = guard.evaluate_adaptive_bimodal_heads_q(systems, fixed_cg_steps=30, tol_rel_sq=tol_sq)
        self.assertEqual(bi["head_count"], 16)
        self.assertEqual(bi["adaptive_mean_steps_q"], "59/8")
        self.assertEqual(bi["step_cut_factor_q"], "240/59")
        self.assertEqual(bi["steps_per_head"][0], 4)
        self.assertEqual(bi["steps_per_head"][-1], 31)

    def test_04_bf16_spd_break_swamping_and_stagnation_detector(self) -> None:
        H_exact = [
            [Fraction(1027, 8), Fraction(515, 256)],
            [Fraction(515, 256), Fraction(65, 2048)],
        ]
        det_ex, det_bf = guard.verify_bf16_spd_break_q(H_exact)
        self.assertEqual(det_ex, Fraction(1795, 65536))
        self.assertEqual(det_bf, Fraction(-1, 4096))

        # Swamping & exact RNE ties
        swamped = guard.bf16_round_q(guard.bf16_round_q(Fraction(64, 1) + Fraction(1, 4)) + Fraction(1, 4))
        self.assertEqual(swamped, Fraction(64, 1))
        self.assertEqual(guard.bf16_round_q(guard.ZERO), guard.ZERO)
        self.assertEqual(guard.bf16_round_q(Fraction(-3, 2)), Fraction(-3, 2))

        # Stagnation detector on A2 BF16 trace vs exact CG
        A2 = [[Fraction(257, 4), Fraction(48, 1)], [Fraction(48, 1), Fraction(145, 4)]]
        q2 = [guard.ONE, -guard.ONE]
        tr_bf = guard.bf16_cg_trace(A2, q2, 10)
        self.assertEqual(tr_bf["reported_r_sq"], Fraction(2153, 262144))
        self.assertEqual(tr_bf["true_r_sq"], Fraction(93433, 4096))

        st_bf = guard.detect_cg_stagnation_q(A2, q2, tr_bf["x"], tr_bf["reported_r_sq"])
        self.assertTrue(st_bf["stagnated"])
        self.assertTrue(st_bf["drift_flag"])
        self.assertTrue(st_bf["growth_flag"])

        tr_ex = guard.cg_solve_exact(A2, q2, max_steps=2)
        st_ex = guard.detect_cg_stagnation_q(A2, q2, tr_ex["x"], tr_ex["r_final_sq"])
        self.assertFalse(st_ex["stagnated"])
        self.assertFalse(st_ex["drift_flag"])
        self.assertFalse(st_ex["growth_flag"])

        # False zero residual claimed on wrong iterate MUST trigger drift_flag
        st_zero_lie = guard.detect_cg_stagnation_q(A2, q2, [guard.ZERO, guard.ZERO], guard.ZERO)
        self.assertTrue(st_zero_lie["stagnated"])
        self.assertTrue(st_zero_lie["drift_flag"])

    def test_05_spectral_cap_and_negative_controls(self) -> None:
        neg = guard.run_negative_controls()
        self.assertTrue(neg["all_rejected"])
        self.assertEqual(neg["controls_passed"], 14)

        H_sing = [[guard.ONE, guard.TWO], [guard.TWO, Fraction(4, 1)]]
        H_reg = guard.verify_spd_regularization_q(H_sing, Fraction(1, 4))
        guard.verify_spectral_diag_floor_q(H_reg, Fraction(1, 4))

        self.assertGuardError(
            "ERR_KAPPA_NO_SEPARATION",
            guard.verify_kappa_cap_separation_q,
            Fraction(1500, 1),
            Fraction(1600, 1),
            Fraction(1601, 1),
        )
        self.assertGuardError(
            "ERR_FP32_PRECISION_FLOOR",
            guard.verify_precision_cliff_q,
            Fraction(10, 1),
            Fraction(1, 1000),
        )

    def test_06_committed_certificate_parity_and_tamper_rejection(self) -> None:
        cert = guard.verify_committed_certificate(STUDY_DIR)
        self.assertEqual(cert["status"], "PASS")
        self.assertEqual(cert["witnesses"]["spectral_condition_cap"]["uncapped_t2000_kappa_q"], "8001/1")
        self.assertEqual(cert["witnesses"]["spectral_condition_cap"]["capped_t2000_kappa_floor"], 1590)
        self.assertTrue(cert["witnesses"]["spectral_condition_cap"]["capped_t2000_strict_lt_cap"])

        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            cert_dst = tmp_dir.joinpath(guard.CERTIFICATE_FILENAME)
            orig_bytes = STUDY_DIR.joinpath(guard.CERTIFICATE_FILENAME).read_bytes()
            cert_dst.write_bytes(orig_bytes)
            self.assertEqual(guard.verify_committed_certificate(tmp_dir), cert)

            # Tamper value without updating hash -> ERR_CERT_SELF_SHA
            tampered = json.loads(orig_bytes.decode("utf-8"))
            tampered["witnesses"]["spectral_condition_cap"]["capped_t2000_kappa_floor"] = 1591
            cert_dst.write_text(json.dumps(tampered, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            self.assertGuardError("ERR_CERT_SELF_SHA", guard.verify_committed_certificate, tmp_dir)

            # Tamper value AND recompute self-hash -> ERR_CERT_DRIFT
            tampered["certificate_sha256"] = guard.certificate_payload_sha256(tampered)
            cert_dst.write_text(json.dumps(tampered, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            self.assertGuardError("ERR_CERT_DRIFT", guard.verify_committed_certificate, tmp_dir)

            # Float JSON, duplicate key, CRLF, and symlink all fail closed
            cert_dst.write_text('{"a": 1.25}\n', encoding="utf-8")
            self.assertGuardError("ERR_FLOAT_JSON", guard.verify_committed_certificate, tmp_dir)

            cert_dst.write_text('{"a": 1, "a": 2}\n', encoding="utf-8")
            self.assertGuardError("ERR_DUP_JSON_KEY", guard.verify_committed_certificate, tmp_dir)

            cert_dst.write_bytes(orig_bytes.replace(b"\n", b"\r\n"))
            self.assertGuardError("ERR_CRLF_FORBIDDEN", guard.verify_committed_certificate, tmp_dir)

            real_cert = tmp_dir.joinpath("real.json")
            real_cert.write_bytes(orig_bytes)
            cert_dst.unlink()
            cert_dst.symlink_to(real_cert)
            self.assertGuardError("ERR_SYMLINK_FORBIDDEN", guard.verify_committed_certificate, tmp_dir)

    def test_07_cli_check_json_deterministic_and_isolated(self) -> None:
        buf1 = io.StringIO()
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf1):
            rc1 = guard.main(["--check", "--json", "--study-dir", str(STUDY_DIR)])
        with contextlib.redirect_stdout(buf2):
            rc2 = guard.main(["--check", "--json", "--study-dir", str(STUDY_DIR)])
        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(buf1.getvalue(), buf2.getvalue())

        # Reject conflicting --check --write flags
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc_bad = guard.main(["--check", "--write"])
        self.assertEqual(rc_bad, 2)
        self.assertEqual(json.loads(err_buf.getvalue())["code"], "ERR_BAD_FLAGS")

        # Subprocess isolated -I -B check matches direct invocation byte-for-byte
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(STUDY_DIR.joinpath("mesanet_spd_cg_guard.py")), "--check", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, buf1.getvalue())

    def test_08_boundary_inputs_fail_closed_with_codes(self) -> None:
        # parse_q accepts canonical form only, so spec values cannot drift.
        self.assertEqual(guard.parse_q("0/1"), guard.ZERO)
        for bad_q in ("2/4", "-0/5", "01/2", "0/5", "9" * 5000 + "/1"):
            self.assertGuardError("ERR_BAD_Q_STR", guard.parse_q, bad_q)

        # parse_strict_json takes str only and codes every malformed shape.
        self.assertGuardError("ERR_JSON_PARSE", guard.parse_strict_json, b'{"a": 1}')
        self.assertGuardError("ERR_JSON_PARSE", guard.parse_strict_json, "9" * 5000)
        self.assertGuardError("ERR_JSON_PARSE", guard.parse_strict_json, "[" * 100000 + "]" * 100000)
        self.assertGuardError("ERR_FLOAT_JSON", guard.parse_strict_json, '{"a": 1.5}')
        self.assertGuardError("ERR_DUP_JSON_KEY", guard.parse_strict_json, '{"a": 1, "a": 2}')

        # Canonical bytes hold strict JSON only and parse back unchanged.
        payload = {"a": [1, True, None, "x"], "b": {"c": -2}}
        rendered = guard.canonical_json_bytes(payload)
        self.assertEqual(guard.parse_strict_json(rendered.decode("ascii")), payload)
        self.assertGuardError("ERR_BAD_CANONICAL_JSON", guard.canonical_json_bytes, {"a": json.loads("NaN")})
        self.assertGuardError("ERR_BAD_CANONICAL_JSON", guard.canonical_json_bytes, {"a": json.loads("1.5")})
        self.assertGuardError("ERR_BAD_CANONICAL_JSON", guard.canonical_json_bytes, {"a": (1, 2)})
        self.assertGuardError("ERR_BAD_CANONICAL_JSON", guard.canonical_json_bytes, {1: "x"})
        self.assertGuardError("ERR_BAD_CANONICAL_JSON", guard.canonical_json_bytes, {"a": Fraction(1, 2)})

        # The AST checker sees relative imports of banned modules and codes parse failures.
        self.assertGuardError("ERR_AST_BANNED_IMPORT", guard.check_pure_q_ast, "from . import math\n", "bad.py")
        self.assertTrue(guard.check_pure_q_ast("from . import fractions\n", "ok.py")["ast_clean"])
        self.assertGuardError("ERR_AST_PARSE", guard.check_pure_q_ast, "def broken(:\n", "bad.py")
        self.assertGuardError("ERR_AST_PARSE", guard.check_pure_q_ast, b"x = 1\n", "bad.py")


    def test_09_overflow_cycle_symlink_spec_and_element_shapes(self) -> None:
        # BF16 finite range stops at 255 * 2^120. The overflow tie at
        # 511 * 2^119 and anything above it refuse with a code.
        max_finite = Fraction(255 * guard.pow_int(2, 120), 1)
        overflow_tie = Fraction(511 * guard.pow_int(2, 119), 1)
        self.assertEqual(guard.bf16_round_q(max_finite), max_finite)
        self.assertEqual(guard.bf16_round_q(overflow_tie - guard.ONE), max_finite)
        self.assertGuardError("ERR_BF16_OVERFLOW", guard.bf16_round_q, overflow_tie)
        self.assertGuardError(
            "ERR_BF16_OVERFLOW",
            guard.bf16_round_q,
            Fraction(guard.pow_int(2, 128), 1),
        )
        self.assertGuardError(
            "ERR_BF16_OVERFLOW",
            guard.bf16_round_q,
            Fraction(-guard.pow_int(2, 128), 1),
        )
        big = Fraction(guard.pow_int(2, 100), 1)
        self.assertGuardError("ERR_BF16_OVERFLOW", guard.bf16_dot_q, [big], [big])

        # A circular payload refuses instead of hanging. A shared sublist
        # is not a cycle and still renders.
        circular = {"a": []}
        circular["a"].append(circular)
        self.assertGuardError(
            "ERR_BAD_CANONICAL_JSON",
            guard.canonical_json_bytes,
            circular,
        )
        shared = [1, 2]
        rendered = guard.canonical_json_bytes({"a": shared, "b": shared})
        self.assertEqual(
            guard.parse_strict_json(rendered.decode("ascii")),
            {"a": [1, 2], "b": [1, 2]},
        )

        # The certificate write refuses a symlink and leaves its target
        # untouched, matching the read path. A regular write still verifies.
        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            target = tmp_dir.joinpath("target.json")
            target.write_text("ORIGINAL\n", encoding="utf-8")
            tmp_dir.joinpath(guard.CERTIFICATE_FILENAME).symlink_to(target)
            self.assertGuardError(
                "ERR_CERT_WRITE",
                guard.write_committed_certificate,
                tmp_dir,
            )
            self.assertEqual(target.read_text(encoding="utf-8"), "ORIGINAL\n")

        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            written = guard.write_committed_certificate(tmp_dir)
            self.assertEqual(guard.verify_committed_certificate(tmp_dir), written)
            self.assertGuardError(
                "ERR_BAD_PATH",
                guard.verify_committed_certificate,
                td,
            )

        # Spec shape and ranges fail before the witnesses run.
        self.assertGuardError("ERR_BAD_SPEC", guard.verify_mesanet_readout_guards, None)
        for mutate in (
            lambda spec: spec.pop("lambda_min_q"),
            lambda spec: spec.update({"extra_key": 1}),
            lambda spec: spec.update({"cg_tol_eps_q": "-1/10000"}),
            lambda spec: spec.update({"b_gamma_q": "1/1"}),
            lambda spec: spec.update({"cg_test_dims": []}),
            lambda spec: spec.update({"cg_test_dims": [2, 2]}),
            lambda spec: spec.update({"cg_test_dims": [65]}),
            lambda spec: spec.update({"bf16_mantissa_bits": 6}),
            lambda spec: spec.update({"fp32_mantissa_bits": 24}),
            lambda spec: spec.update({"screaming_max_steps_t": 10001}),
            lambda spec: spec.update({"fixed_cg_steps": True}),
        ):
            bad_spec = copy.deepcopy(guard.DEFAULT_SPEC)
            mutate(bad_spec)
            self.assertGuardError(
                "ERR_BAD_SPEC",
                guard.verify_mesanet_readout_guards,
                bad_spec,
            )

        # Matrix and vector elements must be Fraction values, with codes.
        self.assertGuardError("ERR_BAD_Q", guard.ldlt_decompose_q, [["x"]])
        self.assertFalse(guard.ldlt_spd_guard([["x"]]))
        self.assertFalse(guard.ldlt_spd_guard(None))
        self.assertGuardError("ERR_BAD_Q", guard.dot_q, [guard.ZERO], ["x"])
        self.assertGuardError(
            "ERR_DIM_MISMATCH",
            guard.verify_spectral_diag_floor_q,
            [[guard.ONE], []],
            guard.ONE,
        )
        self.assertGuardError(
            "ERR_BAD_Q",
            guard.verify_kappa_cap_separation_q,
            "1",
            guard.TWO,
            guard.ONE,
        )
        self.assertGuardError(
            "ERR_BAD_Q",
            guard.cg_solve_exact,
            [[guard.ONE]],
            ["x"],
        )



if __name__ == "__main__":
    unittest.main()
