"""Find a Java runtime for PMD, and make sure it answers before PMD uses it."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .procgroup import run_group

# `java -version` answers in well under a second when Java works.
JAVA_PROBE_TIMEOUT = 10.0


def _java_candidate() -> str | None:
    java_home = os.environ.get("JAVA_HOME")
    if java_home and (Path(java_home) / "bin" / "java").is_file():
        return str(Path(java_home) / "bin" / "java")
    return shutil.which("java")


_PROBED: dict[str, bool] = {}


def _java_works(java: str) -> bool:
    """Run ``java -version`` once per path; on timeout kill its whole process group.

    PMD's launcher runs ``java -version`` with no timeout. On macOS without a JDK,
    ``/usr/bin/java`` is a stub that can hang there for good, and killing the launcher
    leaves that java running. Probing here first keeps PMD away from such a java.
    """
    if java not in _PROBED:
        try:
            result = run_group([java, "-version"], JAVA_PROBE_TIMEOUT, dict(os.environ))
            _PROBED[java] = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _PROBED[java] = False
    return _PROBED[java]


def find_java() -> str | None:
    """``$JAVA_HOME/bin/java``, else ``java`` on PATH, if it answers ``-version``."""
    java = _java_candidate()
    if java is None or not _java_works(java):
        return None
    return java
