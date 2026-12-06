"""Claude Code hook handler (``codehealth hook``)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from codehealth import hook

from .test_delta import CLEAN, NESTED, commit_file


def run(event: dict, project: Path, **env: str) -> hook.Outcome:
    return hook.handle(event, {"CLAUDE_PROJECT_DIR": str(project), **env})


def stop(active: bool = False) -> dict:
    return {"hook_event_name": "Stop", "stop_hook_active": active}


def bash(command: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


@pytest.fixture
def worse(repo: Path) -> Path:
    commit_file(repo, "a.py", CLEAN)
    (repo / "new.py").write_text(NESTED)  # untracked on purpose
    return repo


def test_folder_that_is_not_a_codebase_is_ignored(tmp_path):
    (tmp_path / "notes.py").write_text(NESTED)
    assert run(stop(), tmp_path).code == hook.ALLOW
    edit = {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "notes.py")}}
    assert run(edit, tmp_path).stdout == ""


def test_stop_blocks_on_untracked_regression(worse):
    outcome = run(stop(), worse)
    assert outcome.code == hook.BLOCK
    assert "new.py: degraded" in outcome.stderr


def test_stop_loop_guard_and_clean_tree(worse):
    assert run(stop(active=True), worse).code == hook.ALLOW
    (worse / "new.py").unlink()
    assert run(stop(), worse).code == hook.ALLOW


@pytest.mark.parametrize("command,blocked", [
    ("git add -A && git commit -m wip", True),
    ("git -C . push origin main", True),
    ("git status", False),
    ("ls -la", False),
])
def test_pre_tool_use_gates_commit_and_push_only(worse, command, blocked):
    assert (run(bash(command), worse).code == hook.BLOCK) is blocked


def test_post_tool_use_returns_review_as_context(worse):
    edit = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(worse / "new.py")}}
    payload = json.loads(run(edit, worse).stdout)
    context = payload["hookSpecificOutput"]["additionalContext"]
    assert payload["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "CodeHealth review of" in context and "Deep, Nested Complexity" in context


def test_post_tool_use_skips_unsupported_files(worse):
    (worse / "README.md").write_text("# hi\n")
    edit = {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"file_path": str(worse / "README.md")}}
    assert run(edit, worse) == hook.Outcome()


def test_manifest_folder_without_git_gets_reviews_but_no_gate(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    (tmp_path / "a.py").write_text(NESTED)
    assert run(stop(), tmp_path).code == hook.ALLOW
    edit = {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "a.py")}}
    assert "CodeHealth review" in run(edit, tmp_path).stdout


def test_plugin_copy_defers_to_managed_gate(worse, monkeypatch, tmp_path):
    marker = tmp_path / "codehealth-gate.sh"
    marker.write_text("#!/bin/sh\n")
    monkeypatch.setattr(hook, "MANAGED_GATES", (marker,))
    assert run(stop(), worse, CODEHEALTH_HOOK_SOURCE="plugin").code == hook.ALLOW
    assert run(stop(), worse).code == hook.BLOCK  # the managed copy itself still gates


def test_main_reads_stdin_and_prints_reason(worse, capsys):
    code = hook.main(io.StringIO(json.dumps(stop())), {"CLAUDE_PROJECT_DIR": str(worse)})
    assert code == hook.BLOCK
    assert "quality gate failed" in capsys.readouterr().err


def test_main_ignores_non_json(capsys):
    assert hook.main(io.StringIO("not json"), {}) == hook.ALLOW
