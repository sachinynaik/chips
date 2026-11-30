# Chips Luna evidence manifest — 2026-09-20

This manifest identifies locally retained evidence; it is not an efficacy
claim. The raw records below live in `data/evaluation/` or the local Postgres
instance and are excluded from Git by `.git/info/exclude`. Do not delete those
stores merely because this manifest exists: hashes and artifact IDs cannot
reconstruct the underlying data.

## Ranked-memory-score v1 screen

- Frozen source: `1bcdaed72ce05cf023a77d459cd04de0c99fcc88`.
- Model/cap: `gpt-5.6-luna`, 720 seconds per arm.
- Brief: `brief:bcdfa688-261f-4b24-aed7-6cf35c6e835f`; verified agent
  projection SHA-256 `a41a362cdad30155c8c09817196cd61116bce3b9374d7429a9c00db6a974905f`.
- Evaluator DB: `chips_ranked_score_20260920`.
- Completed pair artifact IDs and database content hashes:

| Pair artifact ID suffix | Content SHA-256 | Order |
|---|---|---|
| `ranked-score-luna-p1` | `b5223c9c50920106e83903e13131c6b14e78e25892702748f75c632a0e6d3d08` | control, Chips |
| `ranked-score-luna-p2` | `1bf221c14df0a282fe5991305e0ccd69bc2c26f3d74038944d32b006ab354270` | Chips, control |
| `ranked-score-luna-p3-recovered` | `773932b97bc18d37e7f4f255bcc9e474a0863719e32c29c191134f7df450eddb` | control, Chips |

Prefix each suffix with `forward-pair-screen:` to resolve its immutable
database artifact. The corresponding candidate snapshot artifact IDs, in
pair/arm order, are:

| Pair | Control snapshot | Chips snapshot |
|---|---|---|
| P1 | `forward-candidate-snapshot:15c052e5ba99177e9e87a10f2758d6969a981546df22103c5e6efc660a069cb0` | `forward-candidate-snapshot:812008734e6529c96388a1e48a08f891c47b1b9372d8b97d7bf9cfeb634601fb` |
| P2 | `forward-candidate-snapshot:296adc1d813ff39d81ac97dcecbd7be8a6666b93a2ae107655842b0a59b7b2db` | `forward-candidate-snapshot:aae5d1fea0adf3ef3274a399207da1e838742d645957aa8fab9cc24c8ea36960` |
| P3 | `forward-candidate-snapshot:411360df4df2fb53db894bda43674b5776d7d5582770694e216a15257e439f01` | `forward-candidate-snapshot:8527234f1b0dcc6ea841c38cbf96552dc9f90959ada0fa18ee04688f246f9b10` |

The six raw trace files are in
`data/evaluation/ranked_score_trace_spool/<pair-id>/`. Each filename embeds
the file's SHA-256, verified again with `Get-FileHash`. The exact filenames
are listed below to avoid relying on a directory sweep:

| Pair / arm | Trace filename |
|---|---|
| P1 control | `baseline-9f879f47345f9fb8ca0e21b6089188cfc6ef3645c731991a6401fb9201262d01.json` |
| P1 Chips | `chips-bed23fda0d11187e741fe2180d4807f5c243539c51b5b4d8a1cc8e0444ffc0e6.json` |
| P2 control | `baseline-34b7322077ce61acca322e85d591edd634edd9c2739bdc4d6851fe6444152463.json` |
| P2 Chips | `chips-10176c7a576a60f59529acf8e02c8a1920f5a581d67d6f7fdb8f99fae0c42f54.json` |
| P3 control | `baseline-757e284691912e0320efd64079c61deb6b0af4f3f94d6444f3a444a3d959fcd5.json` |
| P3 Chips | `chips-ad3c0ebf3f5ab22c623f06747751b2b4063325963ed89b9d1584e0ee5744ef42.json` |

Other retained file SHA-256 values:

| Local path | SHA-256 |
|---|---|
| `data/evaluation/ranked_memory_score_contract_2026-09-20.md` | `480cdeea9a89bd641ef95561c9d0a438c484f9edb1fa614c3e046a58692ef0a4` |
| `data/evaluation/ranked_memory_score_luna_report_2026-09-20.md` | `a28ca1bf772dfcdfe49edd87b9e7fb3d49a451ffd690d4eff2a6cdf0579ec80f` |
| `data/evaluation/ranked_memory_score_reference.patch` | `45b9abfa424e6ee6365f87e35106db6f14fd64941b7cc6dbb9b270d82ea0d5a5` |
| `scripts/_verify_ranked_memory_score_candidate.py` | `48af3b0b9a935e55d007ac8255d74b79fb1d3e1cb3b9797222523057266e8a79` |
| `scripts/_calibrate_ranked_memory_score_brief.py` | `b762dd446464b3a60ffb5fd7600e08337c9cb1fe126386db593dce2de36afab1` |
| `scripts/audit_ranked_score_candidates.py` | `d9e83491526f0867210e314a7f0424bec792576eb4d1cb6b888e0ffa112c327d` |

## Validity correction

The v1 prompt asked for a "numeric score" and rejection of "nonnumeric"
scores, but did not explicitly state whether the string `"0.9"` is invalid.
The hidden verifier rejects it. All three passing candidates used a native
numeric-type check; all three rejected candidates converted strings with
`float(...)` while still rejecting NaN and infinity. This is a
prompt/verifier mismatch, so the 2/3 control versus 1/3 Chips verifier tally
must **not** be cited as a brief efficacy result. The brief's source proof is
a separate, valid observation. The detailed corrected report remains at
`data/evaluation/ranked_memory_score_luna_report_2026-09-20.md`.

The earlier Luna compact-brief reports remain at
`data/evaluation/uncited_learning_luna_compact_brief_2026-09-20.md` and
`data/evaluation/task5_luna_compact_brief_2026-09-20.md`; their local SHA-256
values at manifest creation were respectively
`fc20d63c164d268094e3726a4be62ad120a2206c630b93dc37033fc858330c18`
and `3bc7db0e91e7a50c7988c9c799b5c5247558455ca90f1db715192960370068c1`.
Their raw traces reside in their respective `*_trace_spool` directories and
their immutable reports in `chips_uncited_learning_20260920` and
`chips_task5_verified_brief_20260920`.

## Ranked-memory-score v2 repair

The v2 prompt explicitly excludes numeric-looking strings and was checked for
byte-equivalent task text before dispatch. Two counterbalanced Luna pairs,
each with a 720-second per-arm cap, are preserved in local database
`chips_ranked_score_v2_20260920` as
`forward-pair-screen:ranked-score-v2-luna-p1` and
`forward-pair-screen:ranked-score-v2-luna-p2`. The four raw trace files are in
`data/evaluation/ranked_score_v2_trace_spool/<pair-id>/`; their SHA-256 values
are embedded in their filenames. The live brief ID was
`brief:705e50e9-715b-4a35-ab0d-24260ee92d6e`, with audited agent
projection SHA-256
`784255a05305f4434d19569dabf4f49202a5414fcc9be493694e93b985f49e45`.

| Local evidence file | SHA-256 |
|---|---|
| `data/evaluation/ranked_memory_score_v2_contract_2026-09-20.md` | `55ce93ba73545416ce34dc8eda57fa38dd664d1be5ebebbe83fa9f533093aa3b` |
| `data/evaluation/ranked_memory_score_v2_luna_report_2026-09-20.md` | `f5261777866f81c976db369823cb43701ab70ee2751282e79542f2690a17ab78` |
| `scripts/_verify_ranked_memory_score_v2_candidate.py` | `dd99209eb15a7bc19330f33ab6107b17198904818d02b9877a8a31eb9ef93085` |

Chips accepted 2/2, control 1/2. The P2 control implementation passed the
hidden behavior check but failed its own exact-float regression assertion.
This is an exploratory task already seen during v1 diagnosis, **not** a
held-out efficacy result. See the local v2 report for per-arm measurements and
the acceptance distinction.
