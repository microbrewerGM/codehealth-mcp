"""A PMD or java that hangs is killed together with everything it started."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from codehealth import java_runtime
from codehealth.procgroup import run_group

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_timeout_kills_the_grandchild_too(tmp_path):
    pid_file = tmp_path / "pid"
    script = f"sleep 60 & echo $! > {pid_file}; wait"
    with pytest.raises(subprocess.TimeoutExpired):
        run_group(["/bin/sh", "-c", script], 1.0, dict(os.environ))
    grandchild = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while _alive(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(grandchild)


def test_run_group_returns_output_and_status():
    script = "echo out; echo err >&2; exit 3"
    result = run_group(["/bin/sh", "-c", script], 5.0, dict(os.environ))
    assert (result.returncode, result.stdout, result.stderr) == (3, "out\n", "err\n")


def _fake_java(tmp_path, body: str) -> str:
    java = tmp_path / "java"
    java.write_text(f"#!/bin/sh\n{body}\n")
    java.chmod(0o755)
    return str(java)


def test_hanging_java_counts_as_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(java_runtime, "JAVA_PROBE_TIMEOUT", 0.5)
    monkeypatch.setattr(java_runtime, "_PROBED", {})
    java = _fake_java(tmp_path, "sleep 60")
    monkeypatch.setattr(java_runtime, "_java_candidate", lambda: java)
    assert java_runtime.find_java() is None
    assert java_runtime._PROBED == {java: False}  # probed once, then remembered


def test_working_java_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(java_runtime, "_PROBED", {})
    java = _fake_java(tmp_path, "exit 0")
    monkeypatch.setattr(java_runtime, "_java_candidate", lambda: java)
    assert java_runtime.find_java() == java


def test_failing_java_counts_as_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(java_runtime, "_PROBED", {})
    java = _fake_java(tmp_path, "exit 1")
    monkeypatch.setattr(java_runtime, "_java_candidate", lambda: java)
    assert java_runtime.find_java() is None
