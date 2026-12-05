# Three-Device Benchmark — 2026-12-02 (Phase 7, P7-1)

Companion to `three-device-2026-12-02.json` (raw per-device results).
Extends `full-2026-12-02.md` (corpus-mode run) with a cross-device
comparison on **identical data**, as the Phase 7 roadmap requires.

## Method

1. A verified online backup of the live store `H:\UAMI\data` was created
   with `synmory backup create` (backup dir
   `H:\UAMI\bench-p71-identical-backup\data-20261202-190608`).
2. The backup was restored into three fresh data roots, one per device:

   | Device | Volume | Path |
   |---|---|---|
   | HPE MB012000JWDFD HPD4, 12 TB SATA HDD | `H:` | `H:\UAMI\bench-p71-identical\hdd-sata-12tb` |
   | GGM, 2 TB NVMe SSD | `F:` | `F:\Synmory_Benchmark_NVME` |
   | Samsung SSD 850 EVO 2TB, SATA SSD | `D:` | `D:\Synmory_Benchmark_SATA_SSD` |

3. The three restored databases are **byte-identical**: SHA-256
   `21A0F0478448BCD8D1EE05243C943CBB0DB6BA3E15D29D994CC52888516C06B8`
   (verified with `Get-FileHash` on all three). Store state before each run:
   39 live records, 39 readable, deterministic search query
   `applied uami restart procedure`.
4. Each root was benchmarked with `synmory bench --full --loaded
   --iterations 40`, **sequentially** (no cross-device I/O overlap). Loaded
   mode reads existing live records; write operations (retain/relate/revise)
   land on fresh `bench`-namespace records, so the pre-existing data is never
   mutated.

Device identities verified with `Get-Disk`/`Get-Volume` on 2026-12-02
(`DISK1` SATA→`H:`, `DISK4` NVMe→`F:`, `DISK0` SATA→`D:`). This run corrects
the drive-identity error in ADR-0004 (amended 2026-12-02): `H:` is an
**internal SATA spinning drive**, not an external USB disk.

## Results (p95, ms)

| Operation | SATA HDD 12 TB (`H:`) | NVMe 2 TB (`F:`) | SATA SSD 2 TB (`D:`) |
|---|---|---|---|
| `retain` | 34.50 | 5.02 | 3.54 |
| `search` | 162.14 | 25.14 | 18.53 |
| `context` | 437.82 | 59.91 | 51.58 |
| `get` | 30.29 | 2.60 | 1.49 |
| `history` | 0.10 | 0.08 | 0.08 |
| `relate` | 24.53 | 2.23 | 1.47 |
| `revise` | 36.69 | 7.65 | 7.32 |

## Results (p50, ms)

| Operation | SATA HDD 12 TB (`H:`) | NVMe 2 TB (`F:`) | SATA SSD 2 TB (`D:`) |
|---|---|---|---|
| `retain` | 17.55 | 5.00 | 3.18 |
| `search` | 92.40 | 23.93 | 14.63 |
| `context` | 346.19 | 55.10 | 33.94 |
| `get` | 8.88 | 1.96 | 1.17 |
| `history` | 0.03 | 0.03 | 0.03 |
| `relate` | 11.67 | 1.97 | 1.30 |
| `revise` | 15.95 | 5.95 | 5.13 |

## Throughput (ops/s, full-run average)

| Operation | SATA HDD 12 TB (`H:`) | NVMe 2 TB (`F:`) | SATA SSD 2 TB (`D:`) |
|---|---|---|---|
| `retain` | 46.9 | 199.0 | 311.1 |
| `search` | 9.6 | 41.7 | 65.0 |
| `context` | 3.1 | 17.9 | 27.2 |
| `get` | 85.0 | 484.4 | 786.0 |
| `history` | 23073.4 | 23998.1 | 22240.8 |
| `relate` | 78.2 | 486.8 | 747.0 |
| `revise` | 48.6 | 148.3 | 154.0 |

## Interpretation

- **The 12 TB SATA HDD is 5–9× slower than either SSD at p95** on every
  operation. `context` p95 is 437.82 ms on the HDD vs 59.91 ms (NVMe) and
  51.58 ms (SATA SSD); `retain` p95 is 34.50 ms vs 5.02 / 3.54 ms. This
  matches ADR-0004's finding that a single durable write + WAL fsync on this
  volume measures 20–60 ms — the difference is the spindle.
- **Both SSDs meet the §17.5 advisory budgets** (retain p95 < 50 ms,
  context p95 < 300 ms) with wide margin; the HDD does not.
- **The 2 TB Samsung 850 EVO SATA SSD is as fast or faster than the GGM NVMe
  drive** on this workload (e.g. `search` p95 18.53 vs 25.14 ms; `context`
  p95 51.58 vs 59.91 ms). On a 39-record store the entire database fits in
  cache, so the NVMe latency advantage mostly vanishes; durable-write
  (fsync) behavior and drive firmware dominate. Both are far inside budget,
  so the choice between them is immaterial to the CM-36 targets.
- **Loaded-mode numbers are lower than the 300-corpus run on `H:`**
  (`full-2026-12-02.json`: retain p95 55.026 ms) because the loaded corpus
  (39 records) is small and fully cache-resident; the corpus run exercised a
  larger, less cache-friendly working set. Both runs corroborate the same
  device hierarchy.
- `history` is memory-bound (all three devices ≈ 0.08 ms p95, ~22k–24k
  ops/s) and demonstrates that the bottleneck on the HDD is durability
  (fsync), not CPU or SQL.

## Budget status (CM-36 / §17.5, advisory)

| Target | SATA HDD | NVMe | SATA SSD |
|---|---|---|---|
| retain p95 < 50 ms | 34.50 ✓ | 5.02 ✓ | 3.54 ✓ |
| context p95 < 300 ms | 437.82 ✗ | 59.91 ✓ | 51.58 ✓ |

(The HDD's `retain` p95 of 34.50 ms here is below 50 ms because the loaded
store is small; the 300-corpus run on the same device measured 55.026 ms,
which is over. The device-level conclusion — HDD exceeds budget, SSDs do not
— is unchanged.)

## Cross-references

- Raw per-device JSON: `three-device-2026-12-02.json`
- Corpus-mode run on `H:` (300 records): `full-2026-12-02.md` / `.json`
- ADR-0004 (durability latency, WAL policy) — amended 2026-12-02 for the
  drive-identity correction
- `docs/benchmarks.md` (reference profile + Phase 1 baseline)
