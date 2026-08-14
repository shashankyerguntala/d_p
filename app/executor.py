"""
app/executor.py

Executes validated, LLM-generated PySpark code SAFELY relative to the
main FastAPI process:

    - Generated code is NEVER executed with exec() inside the FastAPI
      process.
    - The main process serializes the already-loaded source DataFrame to
      a local Parquet file (not the original Excel file, and not
      pandas). This means the generated code never touches the raw
      upload directly.
    - A temporary, self-contained Python script is written to disk. It
      creates its OWN SparkSession, reads the Parquet snapshot into `df`,
      then appends the validated generated code (which must produce
      `result_df`), and finally writes `result_df` back out as Parquet.
    - That script is run in a subprocess with a timeout. stdout, stderr,
      and the exit code are captured.
    - The main process reads the resulting Parquet file back in as the
      analysis result.

This preserves the core security principle from the spec (generated code
never creates/loads the source data itself, and never runs with the
FastAPI process's exec()) while working around the fact that a live
in-memory Spark DataFrame object cannot be handed directly to a separate
OS process.

DEMO-LEVEL SECURITY NOTE:
Subprocess execution plus AST validation is a demo-level security
mechanism and is NOT a hardened production sandbox. A malicious actor
with the ability to bypass the validator could still run arbitrary code
with the permissions of the subprocess. Production deployments should use
a real sandbox (gVisor, Firecracker, restricted containers, seccomp
profiles, non-root users, network-namespace isolation, etc.).
"""

import logging
import os
import shutil
import subprocess
import sys
import uuid

from pyspark.sql import DataFrame, SparkSession

from app.code_validator import validate_code
from app.config import settings

logger = logging.getLogger("data_profiler.executor")

_SCRIPT_TEMPLATE = '''"""Auto-generated execution script. Do not edit by hand."""
from pyspark.sql import SparkSession
from pyspark.sql.functions import (
    col, lit, count, countDistinct, when, sum, avg, min, max, length, trim,
    approx_count_distinct, percentile_approx,
)

INPUT_PATH = {input_path!r}
OUTPUT_PATH = {output_path!r}

spark = SparkSession.builder.appName("data-profiler-exec-subprocess").getOrCreate()
spark.sparkContext.setLogLevel("ERROR")

df = spark.read.parquet(INPUT_PATH)

# ----- BEGIN VALIDATED GENERATED CODE -----
{generated_code}
# ----- END VALIDATED GENERATED CODE -----

if "result_df" not in dir():
    raise RuntimeError("Generated code did not produce a variable named result_df")

result_df.write.mode("overwrite").parquet(OUTPUT_PATH)
spark.stop()
'''


class ExecutionError(Exception):
    """Raised when validation fails, execution fails, or times out."""


def run_generated_analysis(spark: SparkSession, source_df: DataFrame, generated_code: str) -> DataFrame:
    """
    Validates and executes `generated_code` against `source_df` in an
    isolated subprocess, returning the resulting Spark DataFrame.
    """
    validation = validate_code(generated_code)
    if not validation.valid:
        raise ExecutionError(
            "Generated code failed security validation: " + "; ".join(validation.errors)
        )

    run_id = uuid.uuid4().hex[:12]
    run_dir = os.path.abspath(os.path.join(settings.TMP_DIR, run_id))
    os.makedirs(run_dir, exist_ok=True)

    input_path = os.path.join(run_dir, "input.parquet")
    output_path = os.path.join(run_dir, "output.parquet")
    script_path = os.path.join(run_dir, "run_analysis.py")

    try:
        # Snapshot the source dataframe to disk so the subprocess can load
        # it independently (no shared memory, no pickled Spark objects).
        source_df.write.mode("overwrite").parquet(input_path)

        script_contents = _SCRIPT_TEMPLATE.format(
            input_path=input_path,
            output_path=output_path,
            generated_code=generated_code,
        )
        with open(script_path, "w") as f:
            f.write(script_contents)

        logger.info("Running generated analysis in subprocess (run_id=%s)", run_id)
        result = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=settings.CODE_EXECUTION_TIMEOUT_SECONDS,
            cwd=run_dir,
        )

        if result.returncode != 0:
            logger.error("Generated analysis subprocess failed: %s", result.stderr[-2000:])
            raise ExecutionError(
                "The generated analysis failed to execute. "
                "See server logs for details."
            )

        if not os.path.exists(output_path):
            raise ExecutionError("The generated analysis did not produce an output result.")

        result_df = spark.read.parquet(output_path)
        return result_df

    except subprocess.TimeoutExpired as exc:
        logger.error("Generated analysis subprocess timed out (run_id=%s)", run_id)
        raise ExecutionError(
            f"The analysis timed out after {settings.CODE_EXECUTION_TIMEOUT_SECONDS} seconds."
        ) from exc
    finally:
        # Clean up temporary files regardless of success/failure.
        shutil.rmtree(run_dir, ignore_errors=True)
