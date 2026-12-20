"""Run a subprocess in its own process group, and kill the whole group on timeout."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess


def run_group(
    cmd: list[str], timeout: float, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` in its own process group; on timeout kill the whole group.

    ``subprocess.run`` kills only the direct child, so a java started by PMD's shell
    launcher would be left running with init as its parent.
    """
    with subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    ) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
