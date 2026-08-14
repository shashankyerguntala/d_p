"""
app/profiler.py

Deterministic, predefined PySpark profiling logic for the GENERIC_PROFILE
flow. This module NEVER calls the LLM - it is plain PySpark code.

For every column it computes generic metadata (null %, distinct %,
min/max/avg/median for numerics, string-length stats for strings, etc.)
"""

from typing import Any, Dict, List

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import (
    NumericType,
    StringType,
)

# Data types for which numeric aggregates (min/max/avg/median) make sense.
NUMERIC_TYPES = (NumericType,)
STRING_TYPES = (StringType,)


def profile_dataframe(df: DataFrame) -> List[Dict[str, Any]]:
    """
    Computes a metadata profile for every column in `df`.

    Returns a list of dicts, one per column, with the fields described in
    the project spec. Uses a single `.count()` pass for the total row
    count and then per-column aggregate expressions batched together where
    possible to avoid excessive separate Spark actions.
    """
    total_rows = df.count()
    columns_profile: List[Dict[str, Any]] = []

    for field in df.schema.fields:
        col_name = field.name
        data_type = field.dataType
        is_numeric = isinstance(data_type, NUMERIC_TYPES)
        is_string = isinstance(data_type, STRING_TYPES)

        agg_exprs = [
            F.count(F.when(F.col(col_name).isNull(), 1)).alias("null_count"),
            F.approx_count_distinct(F.col(col_name)).alias("distinct_count"),
        ]

        if is_numeric:
            agg_exprs += [
                F.min(F.col(col_name)).alias("min_val"),
                F.max(F.col(col_name)).alias("max_val"),
                F.avg(F.col(col_name)).alias("avg_val"),
                F.percentile_approx(F.col(col_name), 0.5).alias("median_val"),
            ]

        if is_string:
            agg_exprs += [
                F.min(F.length(F.col(col_name))).alias("min_len"),
                F.max(F.length(F.col(col_name))).alias("max_len"),
                F.count(F.when(F.trim(F.col(col_name)) == "", 1)).alias("empty_count"),
            ]

        agg_row = df.agg(*agg_exprs).collect()[0].asDict()

        null_count = agg_row.get("null_count", 0) or 0
        distinct_count = agg_row.get("distinct_count", 0) or 0
        null_pct = round((null_count / total_rows) * 100, 2) if total_rows else 0.0
        distinct_pct = round((distinct_count / total_rows) * 100, 2) if total_rows else 0.0

        sample_values = [
            str(row[col_name])
            for row in df.select(col_name).na.drop().limit(5).collect()
        ]

        column_info: Dict[str, Any] = {
            "column_name": col_name,
            "data_type": data_type.simpleString(),
            "nullable": field.nullable,
            "row_count": total_rows,
            "null_count": null_count,
            "null_percentage": null_pct,
            "distinct_count": distinct_count,
            "distinct_percentage": distinct_pct,
            "min": agg_row.get("min_val") if is_numeric else None,
            "max": agg_row.get("max_val") if is_numeric else None,
            "average": round(agg_row["avg_val"], 4) if is_numeric and agg_row.get("avg_val") is not None else None,
            "median": agg_row.get("median_val") if is_numeric else None,
            "min_length": agg_row.get("min_len") if is_string else None,
            "max_length": agg_row.get("max_len") if is_string else None,
            "empty_count": agg_row.get("empty_count") if is_string else None,
            "sample_values": ", ".join(sample_values),
        }
        columns_profile.append(column_info)

    return columns_profile
