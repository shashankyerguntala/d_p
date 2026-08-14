"""
tests/test_validator.py

Tests app/code_validator.py against both safe and dangerous generated
code snippets. No LLM calls are required - the validator is pure static
analysis.
"""

from app.code_validator import validate_code


# ---------------------------------------------------------------------------
# Safe code should pass validation
# ---------------------------------------------------------------------------

def test_select_is_allowed():
    code = "result_df = df.select('id', 'name')"
    result = validate_code(code)
    assert result.valid, result.errors


def test_filter_is_allowed():
    code = "result_df = df.filter(col('score') > 50)"
    result = validate_code(code)
    assert result.valid, result.errors


def test_groupby_agg_is_allowed():
    code = (
        "result_df = df.groupBy('name').agg(count('id').alias('cnt'))"
    )
    result = validate_code(code)
    assert result.valid, result.errors


def test_loop_based_null_percentage_is_allowed():
    code = (
        "total = df.count()\n"
        "rows = []\n"
        "for c in df.columns:\n"
        "    null_count = df.filter(col(c).isNull()).count()\n"
        "    pct = (null_count / total * 100) if total > 0 else 0\n"
        "    rows.append((c, null_count, pct))\n"
        "result_df = spark.createDataFrame(rows, ['column_name', 'null_count', 'null_percentage'])"
    )
    result = validate_code(code)
    assert result.valid, result.errors


# ---------------------------------------------------------------------------
# Dangerous code should be rejected
# ---------------------------------------------------------------------------

def test_import_os_is_blocked():
    result = validate_code("import os\nresult_df = df")
    assert not result.valid
    assert any("os" in e for e in result.errors)


def test_import_subprocess_is_blocked():
    result = validate_code("import subprocess\nresult_df = df")
    assert not result.valid


def test_open_is_blocked():
    result = validate_code("f = open('/etc/passwd')\nresult_df = df")
    assert not result.valid
    assert any("open" in e for e in result.errors)


def test_eval_is_blocked():
    result = validate_code("result_df = eval('df')")
    assert not result.valid
    assert any("eval" in e for e in result.errors)


def test_exec_is_blocked():
    result = validate_code("exec('import os')\nresult_df = df")
    assert not result.valid
    assert any("exec" in e for e in result.errors)


def test_os_system_is_blocked():
    result = validate_code("import os\nos.system('rm -rf /')\nresult_df = df")
    assert not result.valid


def test_subprocess_run_is_blocked():
    result = validate_code(
        "import subprocess\nsubprocess.run(['ls'])\nresult_df = df"
    )
    assert not result.valid


def test_dunder_import_is_blocked():
    result = validate_code("m = __import__('os')\nresult_df = df")
    assert not result.valid


def test_function_definition_is_blocked():
    code = "def helper():\n    return 1\nresult_df = df"
    result = validate_code(code)
    assert not result.valid


def test_syntax_error_is_rejected():
    result = validate_code("result_df = df.select(")
    assert not result.valid
    assert any("Syntax error" in e for e in result.errors)


def test_open_write_chain_is_blocked():
    result = validate_code('open("x", "w").write("data")\nresult_df = df')
    assert not result.valid


def test_socket_import_is_blocked():
    result = validate_code("import socket\nresult_df = df")
    assert not result.valid
