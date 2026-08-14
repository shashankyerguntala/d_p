"""
app/excel_handler.py

Loads an uploaded .xlsx file into a Spark DataFrame using the
crealytics `spark-excel` connector (a Spark-native Excel data source).
No pandas is used anywhere in this module.

DEMO LIMITATION: for simplicity, we assume the relevant data lives on the
first sheet of the workbook. spark-excel supports selecting a specific
sheet via the `dataAddress` option (e.g. "'Sheet1'!A1") - see
`load_excel_as_dataframe` below for where you would extend this for
multi-sheet support.
"""

import logging
import os
import re
import uuid

from fastapi import UploadFile
from pyspark.sql import DataFrame, SparkSession

from app.config import settings

logger = logging.getLogger("data_profiler.excel_handler")

ALLOWED_EXTENSION = ".xlsx"


class ExcelHandlingError(Exception):
    """Raised for any problem validating, saving, or loading the Excel file."""


def _safe_filename(original_name: str) -> str:
    """
    Generates a safe, unique filename for the uploaded file. Never trusts
    the client-supplied filename directly (prevents path traversal and
    filesystem tricks).
    """
    base = os.path.basename(original_name or "upload")
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", base)
    if not base.lower().endswith(ALLOWED_EXTENSION):
        base += ALLOWED_EXTENSION
    unique_prefix = uuid.uuid4().hex[:12]
    return f"{unique_prefix}_{base}"


def validate_and_save_upload(file: UploadFile, raw_bytes: bytes) -> str:
    """
    Validates the uploaded file (extension + size) and saves it under the
    controlled uploads/ directory with a sanitized filename.

    Returns the absolute path to the saved file.
    """
    if not file.filename or not file.filename.lower().endswith(ALLOWED_EXTENSION):
        raise ExcelHandlingError("Only .xlsx files are supported.")

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise ExcelHandlingError(
            f"File exceeds the maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )
    if len(raw_bytes) == 0:
        raise ExcelHandlingError("Uploaded file is empty.")

    safe_name = _safe_filename(file.filename)
    dest_path = os.path.abspath(os.path.join(settings.UPLOAD_DIR, safe_name))

    # Defense in depth: ensure the resolved path is still inside uploads/.
    upload_root = os.path.abspath(settings.UPLOAD_DIR)
    if not dest_path.startswith(upload_root + os.sep):
        raise ExcelHandlingError("Invalid upload path.")

    with open(dest_path, "wb") as f:
        f.write(raw_bytes)

    logger.info("Saved upload to %s", dest_path)
    return dest_path


def load_excel_as_dataframe(spark: SparkSession, file_path: str) -> DataFrame:
    """
    Loads the Excel file at `file_path` into a Spark DataFrame using the
    spark-excel connector. Requires the connector JAR to be available on
    the Spark classpath (see README for setup via --packages).
    """
    try:
        df = (
            spark.read.format("com.crealytics.spark.excel")
            .option("header", "true")
            .option("inferSchema", "true")
            .option("treatEmptyValuesAsNulls", "true")
            # DEMO LIMITATION: defaults to the first sheet of the workbook.
            # For multi-sheet support, set dataAddress to e.g. "'SheetName'!A1".
            .load(file_path)
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to load Excel file via spark-excel: %s", exc)
        raise ExcelHandlingError(
            "Could not read the Excel file. Ensure it is a valid .xlsx file "
            "and that the spark-excel connector is correctly configured."
        ) from exc

    if not df.columns:
        raise ExcelHandlingError("The Excel file does not contain any columns.")

    return df


def schema_summary(df: DataFrame) -> str:
    """Produces a compact, human-readable schema summary for LLM prompts.

    Only column names and types are included - never actual cell values -
    to avoid sending untrusted or sensitive data to the LLM unnecessarily.
    """
    lines = [f"- {field.name}: {field.dataType.simpleString()}" for field in df.schema.fields]
    return "\n".join(lines)
