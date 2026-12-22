# Weft Host & Organization Telemetry (`weft/runtime/telemetry`)

Codebase **C6** in [`docs/program/decomposition.md`](../../../docs/program/decomposition.md), implementing Interfaces **I1** (64-Byte Telemetry Frame) and **I2** (`SYM-2P/1.0` Wire Packet).

## Purpose and boundary

Collect host hardware metrics and organization repository telemetry, encode them into `SYM-2P/1.0` packets with a SHA-256 tag over the payload (the header sits outside the hash), and pack the 64-byte IEEE-754 uniform buffer (`16 x float32`) consumed by the Aywa browser organism (`C7`).

- **Owns**:
  - `__init__.py`: package exports, 19 names across the four modules below.
  - `host_metrics.py`: Darwin `sysctl` and Linux host hardware readers. The Linux reader uses `os.cpu_count()`, `/proc/meminfo`, and `os.getloadavg()`. The thermal value is a load-derived estimate, marked as an estimate in the result. Absent probes report `"source": "unavailable"` with null values (#16, closed 2026-11-07).
  - `harvester.py`: Moissanite-Labs repository telemetry harvester. The default is the labelled fixture (`"source": "fixture"`). `--live`, `live=True`, or `WEFT_GITHUB_LIVE` set to `1`, `true`, or `yes` fetches the GitHub REST API and labels the result `"source": "github-api"`. A failed or empty live fetch falls back to the labelled fixture. Personal and suspended account identifiers are omitted (#15, closed 2026-11-07).
  - `sym2p_codec.py`: `SYM-2P/1.0` encoder and verifier (#13, closed 2026-11-07).
  - `frame64.py`: 64-byte IEEE-754 uniform frame packer and decoder (`<16f`) and Gini coefficient calculator.
  - `vectors.json`: one SYM-2P conformance vector plus the frame sizes.
  - `test_telemetry.py`: 8 unit and conformance tests.
  - `test_harvester.py`: 16 live harvester payload checks with the network
    mocked (#294, closed 2026-12-15).
  - `test_host_metrics.py`: 6 host reader argument and parser checks.
- **Dependencies**: Python 3 standard library only (`argparse`, `collections.abc`, `hashlib`, `json`, `math`, `numbers`, `os`, `re`, `struct`, `subprocess`, `sys`, `time`, `typing`, `urllib.request`).

## Verification

```bash
python3 -m unittest discover -s weft/runtime/telemetry -p 'test_*.py'
```

30 tests across the three test files. The verify CI job runs the same
command.
