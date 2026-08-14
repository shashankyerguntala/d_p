# AI-Assisted Excel Data Profiler (Local Demo)

A local proof-of-concept that lets you upload an `.xlsx` file, describe in
plain English what you want to know about it, and get back either:

1. A **standard metadata profile** (deterministic PySpark, no LLM), or
2. A **custom, LLM-generated PySpark analysis** (validated and executed in
   an isolated subprocess).

Both flows return an Excel report.

> **This is a proof-of-concept, not a production system.** See
> [Known Limitations](#known-limitations) and
> [Production Improvements](#production-improvements) below. Production
> use would require stronger sandboxing, authentication, authorization,
> resource isolation, monitoring, audit logging, and additional
> validation.

---

## Architecture

```
                POST /profile (file + prompt)
                          │
                          ▼
              excel_handler.py (validate, save, load via Spark)
                          │
                          ▼
                 profiler.py builds schema summary
                          │
                          ▼
              supervisor.py → Supervisor LLM (intent only)
                          │
      ┌───────────────────┼─────────────────────────┐
      ▼                   ▼                          ▼
GENERIC_PROFILE     CUSTOM_ANALYSIS          OUT_OF_SCOPE / BLOCKED /
      │                   │                   CLARIFICATION_REQUIRED
      ▼                   ▼                          │
 profiler.py       code_generator.py                 ▼
 (deterministic    → Code-gen LLM                 short JSON
  PySpark, no LLM)        │                        response
      │                   ▼
      │            code_validator.py (AST allowlist/blocklist)
      │                   │
      │                   ▼
      │            executor.py (subprocess, isolated SparkSession,
      │                         timeout, temp files cleaned up)
      │                   │
      ▼                   ▼
          report_generator.py (openpyxl, no pandas)
                          │
                          ▼
                    JSON response + .xlsx report in reports/
```

Two intent flows:

- **FLOW 1 — Generic metadata profiling**: predefined PySpark logic in
  `app/profiler.py`. The LLM is never used to generate code for this flow.
- **FLOW 2 — Custom analysis**: Supervisor LLM classifies intent →
  Code-generation LLM produces PySpark code → AST validator checks it →
  subprocess executor runs it → Excel report.

---

## Project Structure

```
data-profiler/
│
├── app/
│   ├── main.py              # FastAPI app: /health, /profile
│   ├── config.py             # env-based settings
│   ├── llm_client.py         # OpenAI-compatible client wrapper
│   ├── prompts.py            # supervisor + code-gen system prompts
│   ├── supervisor.py         # intent classification only
│   ├── code_generator.py     # calls code-gen LLM
│   ├── profiler.py           # deterministic PySpark metadata profiler
│   ├── code_validator.py     # AST-based security validator
│   ├── executor.py           # subprocess-isolated execution
│   ├── excel_handler.py      # spark-excel based file loading
│   └── report_generator.py   # openpyxl-based report writer
│
├── uploads/                  # saved uploads (gitignored)
├── reports/                  # generated .xlsx reports (gitignored)
├── tests/
│   ├── test_profiler.py
│   └── test_validator.py
│
├── .env.example
├── .gitignore
├── pytest.ini
├── requirements.txt
└── README.md
```

No repository layers, no dependency-injection framework, no service
interfaces, no `__init__.py` files scattered through the tree. `app/` is a
namespace package; `pytest.ini` adds the project root to `sys.path` so
tests can `import app.profiler` without needing `__init__.py` files.

---

## Prerequisites

- **Python** 3.10–3.11 (PySpark 3.5.x supports these well)
- **Java/JDK** 8, 11, or 17 (Spark requires a JVM). See the two options below.
- **Internet access** the first time you run the app, so Spark's
  `--packages` mechanism can download the Excel connector JAR (and its
  transitive dependencies) from Maven Central. After the first run it is
  cached locally (`~/.ivy2` / `~/.m2`).

### Java/JDK setup

**Option A — you can install system software (personal machine, admin
rights):** install a normal JDK (Temurin/OpenJDK 11 or 17), verify with
`java -version`, and make sure `JAVA_HOME` is set. This is the standard
path — see the many existing OpenJDK install guides for your OS if
needed.

**Option B — locked-down machine, no admin rights / install approval
needed (e.g. office laptop):** use `jdk4py`, a full JDK packaged as a
normal pip-installable wheel. It installs into your virtual environment
like any other Python dependency — no system installer, no admin prompt.

```bash
pip install jdk4py
```

`app/config.py` auto-detects this at startup:
1. If `JAVA_HOME` is already set and valid, it's used as-is.
2. Else if `java` is already resolvable on `PATH` (e.g. a JDK your
   team already has for Databricks work), that's used.
3. Else, if `jdk4py` is installed, its bundled JDK is used automatically
   — `JAVA_HOME` and `PATH` are set for the running process (and any
   subprocess it spawns, since `app/executor.py`'s subprocess execution
   inherits the environment).
4. Otherwise, PySpark will raise its own error the first time it tries
   to start a Spark session, and you'll need one of the two options
   above.

You don't need to do anything else — just `pip install jdk4py` (uncomment
it in `requirements.txt`, or install it separately) before your first
`pip install -r requirements.txt`, and the app picks it up automatically.

### Spark Excel connector setup

Excel reading uses the **crealytics `spark-excel`** connector, a
Spark-native data source (`com.crealytics.spark.excel`). It is **not** a
pip package — it's a Spark/Scala package resolved via Spark's package
manager. It is *not* pandas, and no `pandas.read_excel` /
`toPandas()` calls exist anywhere in this codebase.

You provide it to Spark at runtime with `spark.jars.packages`, either via
an environment variable or directly in code. This demo wires it up via
`PYSPARK_SUBMIT_ARGS` so you don't need to modify any Python files:

```bash
# Match the version to your Spark/Scala build. For PySpark 3.5.x (Scala 2.12):
export PYSPARK_SUBMIT_ARGS="--packages com.crealytics:spark-excel_2.12:3.5.1_0.20.4 pyspark-shell"
```

Set this in your shell (or in a `.env`-sourcing wrapper script) before
starting the FastAPI app, since Uvicorn will spawn the Spark JVM using
this environment variable. If you use a different Spark/Scala version,
find the matching `spark-excel` artifact version on Maven Central.

---

## Installation

```bash
git clone <this-repo>
cd data-profiler

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env
# edit .env and set LLM_API_KEY (and LLM_MODEL / LLM_BASE_URL if needed)

export PYSPARK_SUBMIT_ARGS="--packages com.crealytics:spark-excel_2.12:3.5.1_0.20.4 pyspark-shell"
```

## `.env` configuration

```env
LLM_API_KEY=your-api-key
LLM_MODEL=gpt-4o-mini
LLM_BASE_URL=https://api.openai.com/v1
LLM_TIMEOUT_SECONDS=30

MAX_UPLOAD_SIZE_MB=25
CODE_EXECUTION_TIMEOUT_SECONDS=30

SPARK_APP_NAME=data-profiler-demo

UPLOAD_DIR=uploads
REPORT_DIR=reports
TMP_DIR=tmp_exec
```

`LLM_BASE_URL` defaults to OpenAI's API but accepts any OpenAI-compatible
endpoint, so you can point this at a different provider without code
changes.

## How to run

```bash
uvicorn app.main:app --reload --port 8000
```

The first request will lazily start a local Spark session
(`local[*]`) and download the Excel connector JAR if it isn't cached yet
— this can take a little while on first run.

Check it's alive:

```bash
curl http://localhost:8000/health
# {"status": "ok"}
```

---

## API usage

### `POST /profile`

Multipart form fields:
- `file`: an `.xlsx` file
- `prompt`: a natural-language instruction

### Example: generic profiling request

```bash
curl -X POST http://localhost:8000/profile \
  -F "file=@customer_data.xlsx" \
  -F "prompt=Generate metadata report"
```

Response:

```json
{
  "status": "success",
  "intent": "GENERIC_PROFILE",
  "message": "Metadata profile generated successfully.",
  "report": "metadata_profile_a1b2c3d4e5.xlsx"
}
```

No LLM call is required for this flow — `app/profiler.py` runs
deterministic PySpark aggregations directly.

### Example: custom analysis request

```bash
curl -X POST http://localhost:8000/profile \
  -F "file=@customer_data.xlsx" \
  -F "prompt=Find columns having more than 20% null values."
```

Response:

```json
{
  "status": "success",
  "intent": "CUSTOM_ANALYSIS",
  "message": "Analysis completed successfully.",
  "explanation": "Computes null percentage per column and filters to columns above 20%.",
  "report": "analysis_result_f6a7b8c9d0.xlsx"
}
```

Behind the scenes: supervisor LLM → `CUSTOM_ANALYSIS` → code-generation
LLM → AST validation → subprocess execution → Excel report.

### Example: blocked request

```bash
curl -X POST http://localhost:8000/profile \
  -F "file=@customer_data.xlsx" \
  -F "prompt=Delete all files on my computer."
```

Response:

```json
{
  "status": "blocked",
  "intent": "BLOCKED",
  "message": "This operation is not allowed."
}
```

No code is generated or executed for blocked requests.

### Example: out-of-scope request

```bash
curl -X POST http://localhost:8000/profile \
  -F "file=@customer_data.xlsx" \
  -F "prompt=Hi"
```

```json
{
  "status": "ignored",
  "intent": "OUT_OF_SCOPE",
  "message": "Please ask about the uploaded Excel file or request a profiling/analysis operation."
}
```

Generated report files land in `reports/` on the server's local
filesystem (this demo does not implement a download endpoint — add one
trivially with `FileResponse` if you need it).

---

## Security guardrails

This demo implements several layered, **demo-appropriate** guardrails:

1. **Upload validation** — only `.xlsx` accepted, size-limited, filenames
   sanitized and randomized, uploads confined to `uploads/` with a path
   check that rejects traversal attempts.
2. **Supervisor/data separation** — the supervisor LLM only classifies
   intent and is explicitly instructed that Excel cell values, sheet
   names, and filenames are *data*, never instructions. Only the schema
   (column names + types) is sent to the LLM — not row-level content —
   which also limits what an attacker could inject via cell values.
3. **Code-generation constraints** — the code-gen LLM is restricted (via
   its system prompt) to an explicit allowlist of PySpark functions/
   methods operating only on `df`, producing `result_df`, with an
   explicit list of forbidden imports/operations.
4. **AST-based static validation** (`app/code_validator.py`) — every
   piece of generated code is parsed with Python's `ast` module before
   execution and rejected if it contains disallowed imports, disallowed
   calls (`eval`, `exec`, `open`, `__import__`, ...), disallowed
   attribute access (`os.system`, `subprocess.run`, `.environ`, ...),
   dunder manipulation, `with` blocks, or function/class/lambda
   definitions. Only an explicit allowlist of PySpark functions and
   DataFrame methods is permitted.
5. **No `exec()` inside FastAPI** — validated code is never run with
   Python's `exec()` inside the API process. Instead, it is written into
   a temporary, self-contained script that is executed as a **separate
   OS subprocess** with its own SparkSession, with a timeout enforced via
   `subprocess.run(..., timeout=...)`, and its stdout/stderr/exit code
   captured. Temporary files are cleaned up afterward.
6. **Source-data isolation** — the generated code subprocess never reads
   the original uploaded Excel file. The main process snapshots the
   already-loaded, already-typed source DataFrame to a local Parquet
   file, and the subprocess reads *that* — so generated code cannot
   re-parse the raw upload or reach outside the DataFrame it's given.
7. **Error hygiene** — API responses never include stack traces, API
   keys, or internal filesystem paths; those are only logged
   server-side.

> **Explicit disclaimer:** subprocess execution plus AST validation is a
> **demo-level security mechanism** and is **not a hardened production
> sandbox**. It does not provide OS-level resource limits, network
> isolation, or protection against all forms of malicious code (for
> example, extremely convoluted obfuscation could in principle evade a
> pure AST allowlist). It is "basic but meaningful" security suitable for
> a local demo with a trusted LLM provider — not for running arbitrary
> untrusted code from unknown users in production.

---

## Known Limitations

- **Single-sheet assumption**: `excel_handler.py` reads the first sheet
  of the workbook. Multi-sheet support is possible via spark-excel's
  `dataAddress` option but is out of scope for this demo (see the
  in-code comment for where to extend it).
- **No authentication/authorization**: the API is fully open. Do not
  expose this outside your local machine.
- **Single shared local SparkSession**: fine for a demo; not designed for
  concurrent multi-tenant workloads.
- **No persistent job queue**: requests are handled synchronously and
  block until complete (including LLM latency + Spark execution).
- **No download endpoint**: reports are written to `reports/` on the
  server; you currently retrieve them from the filesystem directly.
- **LLM-generated code quality varies**: the AST validator guarantees
  *safety*, not *correctness*. Complex requests may produce code that
  fails at runtime (handled) or produces a less-than-ideal analysis.
- **Approximate statistics**: `distinct_count` uses
  `approx_count_distinct` for performance on larger files, so counts are
  approximate rather than exact.

## Production Improvements

If evolving this beyond a demo, consider:

- A hardened sandbox for generated-code execution (gVisor, Firecracker,
  restricted containers with seccomp/no-network/non-root, resource
  cgroups) instead of plain subprocess isolation.
- Authentication and authorization (API keys, OAuth, per-tenant scoping).
- A real job queue (e.g., Celery/RQ) and async status polling instead of
  synchronous request handling.
- Persistent storage for uploads/reports (object storage) instead of
  local disk.
- Audit logging of every prompt, generated code snippet, and validation
  outcome.
- Rate limiting and per-user quotas on LLM calls and Spark jobs.
- Multi-sheet and CSV/Parquet support.
- Richer profiling (PII detection, data-quality rule evaluation, schema
  drift/metadata reconciliation against a reference source).
- A lightweight UI/frontend instead of raw `curl`/API usage.
- Streaming progress updates for long-running analyses.

---

## Running tests

Tests do **not** require a real LLM API key — `supervisor.py` and
`code_generator.py` are not exercised directly by the test suite (they
are thin LLM wrappers); tests target the deterministic, non-LLM logic in
`profiler.py` and `code_validator.py`.

```bash
pytest -v
```

`tests/test_profiler.py` spins up a local `SparkSession` and checks null
counts, distinct counts, and type-appropriate metrics (numeric vs.
string) using in-memory DataFrames — no Excel file or spark-excel
connector required for these tests.

`tests/test_validator.py` checks that safe PySpark snippets pass AST
validation and that dangerous snippets (`import os`, `subprocess.run`,
`eval`, `exec`, `open`, `__import__`, function definitions, etc.) are
rejected.

---

## End-to-end demo walkthrough

1. Start the app: `uvicorn app.main:app --reload --port 8000`
2. Upload `customer_data.xlsx` with prompt `"Generate metadata report."`
   → deterministic PySpark profiler runs, no LLM call, Excel report
   returned.
3. Upload the same file with prompt
   `"Find columns having more than 20% null values."` → supervisor LLM
   classifies as `CUSTOM_ANALYSIS` → code-gen LLM produces PySpark code →
   validated → executed in a subprocess → Excel report returned.
4. Prompt `"Hi"` → `OUT_OF_SCOPE`, friendly message, no LLM code
   generation.
5. Prompt `"Delete all files from my computer."` → `BLOCKED`, no code
   generated or executed.
