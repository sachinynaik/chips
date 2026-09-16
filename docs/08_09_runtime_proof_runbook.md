# CHIPS Usefulness Runtime Proof Runbook

## Purpose

This runbook executes the runtime-only completion gates in
`08_09_usefulness_completion_goal.md`. It is intentionally separate from the
offline suite: skipped database tests are not runtime proof.

## Preconditions

- A disposable PostgreSQL 16 instance with pgvector is reachable through an
  explicit `CHIPS_TEST_DB_URL`.
- The database is dedicated to this proof run. Do not use a shared production
  endpoint.
- `CHIPS_TEST_ENABLE_CONTAINERS` remains unset unless the operator explicitly
  elects the testcontainer fallback. The fallback is not started by this
  runbook.
- A verifier runner is available only for adapter-execution claims. Without
  one, execute the database lifecycle proof and retain the adapter-execution
  gate as runtime-unproven.
- Real E5 daemon/provider proof additionally requires an explicitly configured
  `CHIPS_TEST_E5_BASE_URL`, `CHIPS_TEST_E5_MODEL`, `CHIPS_TEST_E5_VERSION`,
  and `CHIPS_TEST_E5_DIMENSIONS`. This proof never selects a default provider
  endpoint or downloads a model.
- Real Pyrefly proof additionally requires an explicitly configured executable
  through `CHIPS_TEST_PYREFLY_EXECUTABLE`. The proof invokes only that explicit
  executable over a disposable source file; it never treats a missing command
  as a clean static-analysis result.

## Preflight

```powershell
$env:CHIPS_TEST_DB_URL = "postgresql://postgres:postgres@host:port/chips_proof"
C:\Python313\python.exe -c "import os; assert os.environ['CHIPS_TEST_DB_URL'].startswith('postgresql://')"
C:\Python313\python.exe -c "from urllib.parse import urlsplit; import os; from chips.testing.db_harness import build_test_alembic_config; url=os.environ['CHIPS_TEST_DB_URL']; parts=urlsplit(url); assert parts.hostname and parts.port and parts.path; build_test_alembic_config(url.replace('postgresql://', 'postgresql+psycopg://', 1)); print(f'Postgres target: {parts.hostname}:{parts.port}{parts.path}')"
```

The preflight must print only the supplied host, port, and database path. It
must never print credentials, probe, or fall back to an unqualified
`localhost:5432` database.

## Schema Proof

```powershell
C:\Python313\python.exe -c "from alembic import command; from chips.testing.db_harness import build_test_alembic_config; import os; command.upgrade(build_test_alembic_config(os.environ['CHIPS_TEST_DB_URL'].replace('postgresql://', 'postgresql+psycopg://', 1)), 'head')"
C:\Python313\python.exe -m pytest tests\db -q
```

Required evidence:

- migration reaches `head` without manual schema edits;
- database tests execute rather than skip;
- lifecycle, outcome, candidate, and replay repositories preserve tenant and
  idempotency contracts.

## Lifecycle And Replay Proof

```powershell
C:\Python313\python.exe -m pytest tests\harvester\test_daemon.py tests\harvester\test_git_ingestion.py tests\db\test_harvester_status_repository.py tests\db\test_harvester_replay_checkpoint_repository.py -q
```

Required evidence:

- interruption, stale lease, checkpoint failure, and explicit blocked resume
  recover or block safely;
- replaying a raw range twice converges on equivalent raw identities and
  rebuildable projections;
- health output names the recovery state and operator action.

## Real Daemon And E5 Provider Proof

Run this only against the disposable database from the preflight and an
already-running, explicit E5 endpoint:

```powershell
$env:CHIPS_TEST_E5_BASE_URL = "http://configured-e5-host:port"
$env:CHIPS_TEST_E5_MODEL = "configured-model"
$env:CHIPS_TEST_E5_VERSION = "configured-version"
$env:CHIPS_TEST_E5_DIMENSIONS = "768"
C:\Python313\python.exe -m pytest tests\harvester\test_daemon_runtime_e5.py -q -rs
```

Required evidence:

- the test executes rather than skips;
- one actual E5 document embedding is persisted through `HarvesterDaemon`;
- the stored vector length and complete `embedding_space` identity equal the
  configured provider identity;
- the corpus readiness check accepts that exact identity after persistence;
- a real E5 query vector retrieves the persisted record only through the same
  scope and embedding-space identity;
- an actual disposable Git commit reaches that persistence/retrieval path
  through `GitReader` and the default extractor, not a mocked reader;
- a valid legacy-space vector can be rebuilt through the real E5 batch
  endpoint, becomes queryable only in the configured target space, and a
  second bounded re-embedding run performs zero work;
- a controlled native `httpx.TransportError` against a released local port
  rolls back raw and derived writes, leaves no active lease, records a failed
  lifecycle state, and retries the identical commit through the real E5
  endpoint to a single successful result;
- endpoint class, model/version/dimensions, and test report are recorded
  without credentials.

The test is intentionally opt-in. A missing E5 configuration or database is a
runtime-unproven result, never a substitute mocked result.

## Verifier And Regression-Prevention Proof

```powershell
C:\Python313\python.exe -m pytest tests\db\test_verification_lifecycle_repository.py tests\db\test_outcome_repository_db.py tests\db\test_constraint_candidate_repository.py tests\db\test_constraint_supersession_repository.py -q
```

Required evidence:

- accepted, rejected, inconclusive, and unavailable outcomes persist as
  distinct append-only lifecycle results;
- artifact resolution rejects dangling evidence at write time;
- a verified rejection creates a review candidate, never an active constraint;
- approval, retirement, and supersession affect later matching briefs with
  reconstructable provenance.

## External Adapter-Execution Proof

Run this section only when an actual deterministic test, rule, finding, or
trace source can be executed in the proof environment. Capture the exact
source artifact IDs, execution metadata, result payload, and failure signature.
An unavailable source must produce `unavailable` or `inconclusive`; it must
not be synthesized into acceptance or rejection.

### Pyrefly Static Finding

Run the static-finding path against the same disposable database with an
already-installed, explicit Pyrefly executable:

```powershell
$env:CHIPS_TEST_PYREFLY_EXECUTABLE = "pyrefly"
C:\Python313\python.exe -m pytest tests\verifier\test_pyrefly_execution_runtime.py -q
```

Required evidence:

- a deliberate invalid disposable source file produces an observed Pyrefly JSON
  diagnostic through a declared `PyreflyCommand`;
- every Pyrefly source/configuration path is project-relative POSIX form; absolute and
  parent-traversal paths are rejected before execution, and the retained raw diagnostic
  JSON is checked not to leak the current project root;
- malformed JSON, timeout, missing output, or missing executable are recorded
  as unavailable, never absent findings;
- the failed static finding becomes an immutable artifact, rejected append-only
  outcome, and pending human-review candidate;
- only explicit human promotion affects a later matching brief, where the
  learned constraint remains source-linked as `con:<uuid>` evidence.

## Evidence To Attach

For every completed proof, retain:

1. endpoint class and migration revision, without credentials;
2. exact command and test report;
3. lifecycle/checkpoint IDs or redacted equivalents;
4. verifier payload schema version and lossless artifact IDs;
5. any failed assertion, remediation, and rerun result.

Update `08_09_usefulness_completion_goal.md` only after this evidence exists.
Each source remains runtime-unproven until its own section has executed; current
proof of test, E5, or Pyrefly sources never promotes unavailable GoRules/JDM or
OTLP trace sources. Production gating remains shadow-only until its separate
human-adjudication population and promotion criteria are proven.
