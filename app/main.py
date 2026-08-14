"""
app/main.py

FastAPI entrypoint for the AI-assisted Excel data profiling demo.

Endpoints:
    GET  /health
    POST /profile

This file wires together the modules in app/ - it intentionally contains
orchestration logic only, no business logic of its own.
"""

import logging
import os

logging.basicConfig(level=logging.INFO)

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse
from pyspark.sql import SparkSession

from app.code_generator import generate_analysis_code, CodeGenerationError
from app.code_validator import validate_code
from app.config import settings
from app.excel_handler import (
    ExcelHandlingError,
    load_excel_as_dataframe,
    schema_summary,
    validate_and_save_upload,
)
from app.executor import ExecutionError, run_generated_analysis
from app.profiler import profile_dataframe
from app.report_generator import generate_analysis_report, generate_metadata_report
from app.supervisor import classify_intent

logger = logging.getLogger("data_profiler.main")

app = FastAPI(
    title="AI-Assisted Excel Data Profiler (Demo)",
    description=(
        "Local proof-of-concept: upload an .xlsx file, describe what you "
        "want, and get either a standard metadata profile or an "
        "LLM-generated custom PySpark analysis, both as Excel reports."
    ),
    version="0.1.0",
)

_spark: SparkSession | None = None


def get_spark() -> SparkSession:
    """Lazily creates a single shared local SparkSession for the demo."""
    global _spark
    if _spark is None:
        _spark = (
            SparkSession.builder.appName(settings.SPARK_APP_NAME)
            .master("local[*]")
            .config("spark.ui.showConsoleProgress", "false")
            # spark-excel connector; see README for --packages setup.
            .getOrCreate()
        )
        _spark.sparkContext.setLogLevel("ERROR")
    return _spark


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/profile")
async def profile(file: UploadFile = File(...), prompt: str = Form(...)):
    if not prompt or not prompt.strip():
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "A 'prompt' is required."},
        )

    spark = get_spark()

    # 1-3. Validate, save, and load the uploaded file.
    try:
        raw_bytes = await file.read()
        saved_path = validate_and_save_upload(file, raw_bytes)
        df = load_excel_as_dataframe(spark, saved_path)
    except ExcelHandlingError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(exc)})
    except Exception:  # noqa: BLE001
        logger.exception("Unexpected error while loading the uploaded file")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": "Failed to process the uploaded file."},
        )

    schema_text = schema_summary(df)

    # 4-5. Classify intent via the supervisor LLM.
    classification = classify_intent(prompt, schema_text)
    intent = classification["intent"]
    reason = classification.get("reason", "")

    if intent == "OUT_OF_SCOPE":
        return {
            "status": "ignored",
            "intent": intent,
            "message": "Please ask about the uploaded Excel file or request a profiling/analysis operation.",
        }

    if intent == "BLOCKED":
        return {
            "status": "blocked",
            "intent": intent,
            "message": "This operation is not allowed.",
        }

    if intent == "CLARIFICATION_REQUIRED":
        return {
            "status": "clarification_required",
            "intent": intent,
            "message": reason or "Could you clarify what analysis you'd like performed on the file?",
        }

    if intent == "GENERIC_PROFILE":
        try:
            profile_rows = profile_dataframe(df)
            report_path = generate_metadata_report(profile_rows, file.filename)
        except Exception:  # noqa: BLE001
            logger.exception("Generic profiling failed")
            return JSONResponse(
                status_code=500,
                content={"status": "error", "message": "Failed to generate the metadata profile."},
            )

        return {
            "status": "success",
            "intent": intent,
            "message": "Metadata profile generated successfully.",
            "report": os.path.basename(report_path),
        }

    if intent == "CUSTOM_ANALYSIS":
        try:
            generation = generate_analysis_code(prompt, schema_text, df.columns)
        except CodeGenerationError as exc:
            return JSONResponse(
                status_code=502,
                content={"status": "error", "message": f"Code generation failed: {exc}"},
            )

        code = generation["code"]
        validation = validate_code(code)
        if not validation.valid:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "blocked",
                    "intent": intent,
                    "message": "Generated analysis code failed security validation.",
                    "errors": validation.errors,
                },
            )

        try:
            result_df = run_generated_analysis(spark, df, code)
            report_path = generate_analysis_report(
                result_df, file.filename, generation.get("explanation", "")
            )
        except ExecutionError as exc:
            return JSONResponse(status_code=422, content={"status": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001
            logger.exception("Custom analysis execution failed")
            return JSONResponse(
                status_code=500,
                content={"status": "error", "message": "Failed to execute the requested analysis."},
            )

        return {
            "status": "success",
            "intent": intent,
            "message": "Analysis completed successfully.",
            "explanation": generation.get("explanation", ""),
            "report": os.path.basename(report_path),
        }

    # Should be unreachable given supervisor validation, but fail safely.
    return JSONResponse(
        status_code=400,
        content={"status": "error", "message": "Unrecognized request intent."},
    )
