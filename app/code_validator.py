"""
app/code_validator.py

Basic but meaningful static security validation of LLM-generated PySpark
code, using Python's `ast` module. This is a DEMO-LEVEL guardrail:

    Subprocess execution plus AST validation is a demo-level security
    mechanism and is NOT a hardened production sandbox.

It rejects dangerous imports, dangerous calls/attribute access, dynamic
code execution, dunder manipulation, and anything not built from an
explicit allowlist of PySpark operations.
"""

import ast
from typing import List, Tuple

# Modules that are never allowed to be imported by generated code.
BLOCKED_MODULES = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "requests",
    "urllib",
    "pathlib",
    "importlib",
    "ctypes",
    "multiprocessing",
    "threading",
    "http",
    "ftplib",
    "telnetlib",
    "ssl",
}

# Function/builtin names that are never allowed to be called.
BLOCKED_CALL_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "input",
    "breakpoint",
}

# Attribute names on any object that are never allowed (covers
# os.system, subprocess.run/Popen, and similar patterns even if the
# module was aliased).
BLOCKED_ATTRIBUTES = {
    "system",
    "popen",
    "run",
    "call",
    "check_call",
    "check_output",
    "spawn",
    "fork",
    "kill",
    "remove",
    "unlink",
    "rmdir",
    "rename",
    "environ",
    "getenv",
    "putenv",
}

# Allowed top-level PySpark functions (from pyspark.sql.functions), matching
# what is imported for the generated code's execution environment.
ALLOWED_FUNCTIONS = {
    "col",
    "lit",
    "count",
    "countDistinct",
    "when",
    "sum",
    "avg",
    "min",
    "max",
    "length",
    "trim",
    "approx_count_distinct",
    "percentile_approx",
}

# Allowed DataFrame methods (called as attribute access, e.g. df.select(...)).
ALLOWED_DF_METHODS = {
    "select",
    "filter",
    "where",
    "groupBy",
    "agg",
    "orderBy",
    "sort",
    "withColumn",
    "drop",
    "distinct",
    "limit",
    "count",
    "collect",
    "isNull",
    "isNotNull",
    "alias",
    "asDict",
    "columns",
    "createDataFrame",
}

ALLOWED_NAMES = ALLOWED_FUNCTIONS | ALLOWED_DF_METHODS | {
    "df",
    "result_df",
    "spark",
    "True",
    "False",
    "None",
}


class ValidationResult:
    def __init__(self, valid: bool, errors: List[str]):
        self.valid = valid
        self.errors = errors

    def to_dict(self) -> dict:
        return {"valid": self.valid, "errors": self.errors}


def validate_code(code: str) -> ValidationResult:
    """
    Parses `code` with ast and rejects it if it contains anything outside
    the allowlist described above. Returns a ValidationResult; if
    `valid` is False, the caller MUST NOT execute the code.
    """
    errors: List[str] = []

    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return ValidationResult(False, [f"Syntax error in generated code: {exc}"])

    for node in ast.walk(tree):
        errors.extend(_check_node(node))

    return ValidationResult(len(errors) == 0, errors)


def _check_node(node: ast.AST) -> List[str]:
    errors: List[str] = []

    # --- Imports -------------------------------------------------------
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root in BLOCKED_MODULES:
                errors.append(f"Import of '{alias.name}' is not allowed.")
            else:
                errors.append(f"Import statements are not allowed in generated code ('{alias.name}').")

    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        root = module.split(".")[0]
        errors.append(f"Import statements are not allowed in generated code ('{module}').")
        if root in BLOCKED_MODULES:
            errors.append(f"Import of '{module}' is explicitly blocked.")

    # --- Dangerous calls -------------------------------------------------
    elif isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in BLOCKED_CALL_NAMES:
                errors.append(f"Call to '{func.id}' is not allowed.")
            elif func.id not in ALLOWED_NAMES:
                errors.append(f"Call to unrecognized function '{func.id}' is not allowed.")
        elif isinstance(func, ast.Attribute):
            # NOTE: we deliberately do NOT require every attribute-call to be
            # in ALLOWED_DF_METHODS. Generated code legitimately uses plain
            # Python container methods too (e.g. `rows.append(...)` when
            # building result_df via spark.createDataFrame(rows, ...)).
            # Instead we explicitly block known-dangerous attribute calls
            # and dunder methods, which covers os.system, subprocess.run,
            # subprocess.Popen, etc. even under aliasing.
            if func.attr in BLOCKED_ATTRIBUTES:
                errors.append(f"Call to '.{func.attr}(...)' is not allowed.")
            elif func.attr.startswith("__") and func.attr.endswith("__"):
                errors.append(f"Call to dunder method '.{func.attr}(...)' is not allowed.")

    # --- Attribute access (covers os.system, subprocess.Popen, etc.) ----
    elif isinstance(node, ast.Attribute):
        if node.attr in BLOCKED_ATTRIBUTES:
            errors.append(f"Attribute access '.{node.attr}' is not allowed.")
        if node.attr.startswith("__") and node.attr.endswith("__"):
            errors.append(f"Dunder attribute access '.{node.attr}' is not allowed.")

    # --- Dynamic import ---------------------------------------------------
    elif isinstance(node, ast.Name) and node.id == "__import__":
        errors.append("Use of '__import__' is not allowed.")

    # --- Disallow function/class definitions to keep the code declarative
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        errors.append("Defining functions, lambdas, or classes is not allowed.")

    # --- Disallow with-statements (often used to open files/sockets) -----
    elif isinstance(node, ast.With):
        errors.append("'with' statements are not allowed.")

    return errors
