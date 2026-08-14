"""
app/config.py

Centralised, simple configuration loading for the demo.

All configuration is read from environment variables (populated from a
local `.env` file via python-dotenv). There is intentionally no
config framework, no layered settings classes, and no secrets manager -
this is a local proof-of-concept.
"""

import logging
import os
import shutil

from dotenv import load_dotenv

# Load variables from a local .env file into the process environment.
# In production you would NOT rely on a plain .env file for secrets.
load_dotenv()

logger = logging.getLogger("data_profiler.config")


def _ensure_java_available() -> None:
    """
    PySpark requires a JVM. On locked-down machines where installing a
    system JDK needs IT approval, this falls back to the pip-installable
    `jdk4py` package (a JDK bundled as a normal Python wheel - no admin
    rights or installer needed, just `pip install jdk4py`).

    Resolution order:
        1. JAVA_HOME already set and points to a real directory -> trust it.
        2. `java` already resolvable on PATH -> trust it.
        3. `jdk4py` is installed -> use its bundled JDK, and set JAVA_HOME
           / PATH for this process (and anything it spawns, since
           subprocesses inherit the environment).
        4. None of the above -> leave things as-is; PySpark will raise its
           own clear error when it tries to start the JVM, and the README
           explains how to fix it.
    """
    java_home = os.getenv("JAVA_HOME")
    if java_home and os.path.isdir(java_home):
        return

    if shutil.which("java"):
        return

    try:
        from jdk4py import JAVA_HOME as BUNDLED_JAVA_HOME
    except ImportError:
        logger.warning(
            "No JAVA_HOME set, no 'java' on PATH, and jdk4py is not installed. "
            "PySpark will fail to start a Spark session until Java is available. "
            "See README.md for options (system JDK or `pip install jdk4py`)."
        )
        return

    java_home_str = str(BUNDLED_JAVA_HOME)
    bin_dir = str(BUNDLED_JAVA_HOME / "bin")

    os.environ["JAVA_HOME"] = java_home_str
    os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
    logger.info("Using jdk4py bundled JDK at %s", java_home_str)


_ensure_java_available()


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Settings:
    """Simple settings holder. No pydantic BaseSettings, no DI - just an object."""

    # --- LLM configuration -------------------------------------------------
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    LLM_TIMEOUT_SECONDS: int = _get_int("LLM_TIMEOUT_SECONDS", 30)

    # --- Execution / upload limits -----------------------------------------
    MAX_UPLOAD_SIZE_MB: int = _get_int("MAX_UPLOAD_SIZE_MB", 25)
    CODE_EXECUTION_TIMEOUT_SECONDS: int = _get_int("CODE_EXECUTION_TIMEOUT_SECONDS", 30)

    # --- Spark configuration -------------------------------------------------
    SPARK_APP_NAME: str = os.getenv("SPARK_APP_NAME", "data-profiler-demo")

    # --- Local paths ---------------------------------------------------------
    UPLOAD_DIR: str = os.getenv("UPLOAD_DIR", "uploads")
    REPORT_DIR: str = os.getenv("REPORT_DIR", "reports")
    TMP_DIR: str = os.getenv("TMP_DIR", "tmp_exec")


settings = Settings()

# Make sure the working directories exist at import time (demo convenience).
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
os.makedirs(settings.REPORT_DIR, exist_ok=True)
os.makedirs(settings.TMP_DIR, exist_ok=True)
