"""
app/report_generator.py

Generates .xlsx reports from Spark data using openpyxl directly. No
pandas is used - rows are collected from Spark DataFrames (or already
computed as plain Python dicts/lists) and written cell-by-cell.
"""

import logging
import os
import uuid
from typing import Any, List, Sequence

from openpyxl import Workbook
from pyspark.sql import DataFrame

from app.config import settings

logger = logging.getLogger("data_profiler.report_generator")

METADATA_HEADERS = [
    "Column Name",
    "Data Type",
    "Nullable",
    "Row Count",
    "Null Count",
    "Null %",
    "Distinct Count",
    "Distinct %",
    "Min",
    "Max",
    "Average",
    "Median",
    "Min Length",
    "Max Length",
    "Empty Count",
    "Sample Values",
]

METADATA_FIELD_ORDER = [
    "column_name",
    "data_type",
    "nullable",
    "row_count",
    "null_count",
    "null_percentage",
    "distinct_count",
    "distinct_percentage",
    "min",
    "max",
    "average",
    "median",
    "min_length",
    "max_length",
    "empty_count",
    "sample_values",
]


def _new_report_path(prefix: str) -> str:
    filename = f"{prefix}_{uuid.uuid4().hex[:10]}.xlsx"
    return os.path.abspath(os.path.join(settings.REPORT_DIR, filename))


def generate_metadata_report(profile_rows: List[dict], source_filename: str) -> str:
    """
    Writes the GENERIC_PROFILE metadata rows (from app/profiler.py) to an
    Excel workbook under reports/. Returns the absolute path.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Metadata Profile"

    ws.append(METADATA_HEADERS)
    for row in profile_rows:
        ws.append([row.get(field) for field in METADATA_FIELD_ORDER])

    summary = wb.create_sheet("Summary")
    summary.append(["Source File", source_filename])
    summary.append(["Total Columns", len(profile_rows)])
    if profile_rows:
        summary.append(["Total Rows", profile_rows[0].get("row_count")])

    _autofit_columns(ws)
    path = _new_report_path("metadata_profile")
    wb.save(path)
    logger.info("Metadata report written to %s", path)
    return path


def generate_analysis_report(result_df: DataFrame, source_filename: str, explanation: str) -> str:
    """
    Writes a CUSTOM_ANALYSIS result DataFrame to an Excel workbook under
    reports/. Collects the (already small, aggregated) result_df and
    writes it row by row with openpyxl - no pandas / toPandas().
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Analysis Result"

    headers = result_df.columns
    ws.append(headers)

    rows: Sequence[Any] = result_df.limit(5000).collect()
    for row in rows:
        ws.append([row[h] for h in headers])

    summary = wb.create_sheet("Summary")
    summary.append(["Source File", source_filename])
    summary.append(["Explanation", explanation])
    summary.append(["Result Row Count", len(rows)])

    _autofit_columns(ws)
    path = _new_report_path("analysis_result")
    wb.save(path)
    logger.info("Analysis report written to %s", path)
    return path


def _autofit_columns(ws) -> None:
    """Simple best-effort column width adjustment for readability."""
    for column_cells in ws.columns:
        length = max((len(str(cell.value)) if cell.value is not None else 0) for cell in column_cells)
        col_letter = column_cells[0].column_letter
        ws.column_dimensions[col_letter].width = min(max(length + 2, 10), 60)
