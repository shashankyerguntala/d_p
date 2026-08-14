"""
tests/test_profiler.py

Tests the deterministic PySpark profiler in app/profiler.py.
No LLM calls, no network - pure Spark logic against small in-memory
DataFrames created directly with createDataFrame (no pandas, no Excel).
"""

import pytest
from pyspark.sql import SparkSession
from pyspark.sql.types import IntegerType, StringType, StructField, StructType

from app.profiler import profile_dataframe


@pytest.fixture(scope="module")
def spark():
    spark = (
        SparkSession.builder.appName("test-profiler")
        .master("local[1]")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    yield spark
    spark.stop()


@pytest.fixture
def sample_df(spark):
    schema = StructType(
        [
            StructField("id", IntegerType(), True),
            StructField("name", StringType(), True),
            StructField("score", IntegerType(), True),
        ]
    )
    data = [
        (1, "alice", 90),
        (2, "bob", None),
        (3, None, 70),
        (4, "dave", 80),
        (5, "", 60),
    ]
    return spark.createDataFrame(data, schema)


def test_profile_returns_one_row_per_column(sample_df):
    profile = profile_dataframe(sample_df)
    assert len(profile) == 3
    names = {row["column_name"] for row in profile}
    assert names == {"id", "name", "score"}


def test_null_counts(sample_df):
    profile = {row["column_name"]: row for row in profile_dataframe(sample_df)}
    assert profile["score"]["null_count"] == 1
    assert profile["name"]["null_count"] == 1
    assert profile["id"]["null_count"] == 0


def test_null_percentage(sample_df):
    profile = {row["column_name"]: row for row in profile_dataframe(sample_df)}
    # 1 null out of 5 rows = 20%
    assert profile["score"]["null_percentage"] == 20.0


def test_numeric_column_has_numeric_stats(sample_df):
    profile = {row["column_name"]: row for row in profile_dataframe(sample_df)}
    score_row = profile["score"]
    assert score_row["min"] == 60
    assert score_row["max"] == 90
    assert score_row["average"] is not None
    # String-only stats should not be computed for numeric columns.
    assert score_row["min_length"] is None
    assert score_row["max_length"] is None


def test_string_column_has_string_stats(sample_df):
    profile = {row["column_name"]: row for row in profile_dataframe(sample_df)}
    name_row = profile["name"]
    assert name_row["min_length"] is not None
    assert name_row["max_length"] is not None
    assert name_row["empty_count"] == 1
    # Numeric-only stats should not be computed for string columns.
    assert name_row["average"] is None
    assert name_row["min"] is None


def test_distinct_counts(sample_df):
    profile = {row["column_name"]: row for row in profile_dataframe(sample_df)}
    assert profile["id"]["distinct_count"] == 5
