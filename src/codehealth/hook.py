"""Claude Code hook handler: ``codehealth hook`` reads one hook event as JSON on stdin.

Events handled (anything else is a no-op):

- ``PostToolUse`` on Edit/Write/MultiEdit: reviews the edited file and returns
  the review to Claude as ``additionalContext`` (advisory, never blocks).
- ``PreToolUse`` on Bash: when the command runs ``git commit`` or ``git push``,
  runs the pre-commit safeguard (untracked files included) and blocks with
  exit code 2 when the gate fails.
- ``Stop``: runs the same gate at the end of Claude's turn when the working
  tree has changes; ``stop_hook_active`` lets Claude stop after one retry.

Folders that are not codebases (no git repository and no project manifest)
are never touched. Exit codes: 0 allow, 2 block (stderr is shown to Claude).
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import delta, gitrepo
from .lang import is_supported

ALLOW, BLOCK = 0, 2
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit"})
GIT_GATED = re.compile(r"\bgit(?:\s+-[^\s]+(?:\s+[^\s-][^\s]*)?)*\s+(?:commit|push)\b")
MANIFESTS = (
    "pyproject.toml", "setup.py", "requirements.txt", "package.json", "go.mod", "Cargo.toml",
    "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "composer.json", "Package.swift",
)
# A gate installed through managed settings; the plugin's copy of the hook stands down for it.
MANAGED_GATES = (
    Path("/Library/Application Support/ClaudeCode/hooks/codehealth-gate.sh"),
    Path("/etc/claude-code/hooks/codehealth-gate.sh"),
)
MAX_CONTEXT = 8000


@dataclass
class Outcome:
    code: int = ALLOW
    stdout: str = ""
    stderr: str = ""


def handle(event: dict, env: dict[str, str]) -> Outcome:
    """Decide what one hook event does; pure apart from reading the repository."""
    if _plugin_defers_to_managed_gate(env):
        return Outcome()
    project = Path(env.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())
    repo = _repo_or_none(project)
    if repo is None and not _has_manifest(project):
        return Outcome()
    handler = _HANDLERS.get(event.get("hook_event_name", ""), _ignore)
    return handler(event, repo)


def _ignore(event: dict, repo: Path | None) -> Outcome:
    return Outcome()


def _on_post_tool_use(event: dict, repo: Path | None) -> Outcome:
    if event.get("tool_name", "Edit") not in EDIT_TOOLS:
        return Outcome()
    return _review_edit((event.get("tool_input") or {}).get("file_path", ""))


def _on_pre_tool_use(event: dict, repo: Path | None) -> Outcome:
    command = str((event.get("tool_input") or {}).get("command", ""))
    return _gate(repo) if repo is not None and GIT_GATED.search(command) else Outcome()


def _on_stop(event: dict, repo: Path | None) -> Outcome:
    return _gate(repo) if repo is not None and not event.get("stop_hook_active") else Outcome()


_HANDLERS = {"PostToolUse": _on_post_tool_use, "PreToolUse": _on_pre_tool_use, "Stop": _on_stop}


def _plugin_defers_to_managed_gate(env: dict[str, str]) -> bool:
    return env.get("CODEHEALTH_HOOK_SOURCE") == "plugin" and any(p.exists() for p in MANAGED_GATES)


def _repo_or_none(path: Path) -> Path | None:
    try:
        return delta.repo_root(path)
    except (gitrepo.GitError, OSError):
        return None


def _has_manifest(path: Path) -> bool:
    return any((path / name).exists() for name in MANIFESTS)


def _reviewable(file_path: str) -> bool:
    path = Path(file_path)
    return bool(file_path) and path.is_file() and is_supported(path)


def _review_edit(file_path: str) -> Outcome:
    if not _reviewable(file_path):
        return Outcome()
    path = Path(file_path)
    from .analysis import review_file

    try:
        review = review_file(path)
    except (ValueError, OSError, RuntimeError) as exc:
        return Outcome(stdout=_context(f"CodeHealth could not review {path}: {exc}"))
    return Outcome(stdout=_context(_format_review(review)))


def _format_review(review) -> str:
    lines = [f"CodeHealth review of {review.path}: {review.score:.2f} ({review.category})"]
    for f in review.findings:
        where = f" in {f.function}" if f.function else ""
        span = f" (lines {f.start_line}-{f.end_line})" if f.start_line is not None else ""
        lines.append(f"- {f.smell}{where}{span}: {f.message}")
    return "\n".join(lines)


def _context(text: str) -> str:
    payload = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text[:MAX_CONTEXT]}}
    return json.dumps(payload)


def _gate(repo: Path) -> Outcome:
    try:
        summary = delta.pre_commit_safeguard(repo, include_untracked=True)
    except (ValueError, OSError, RuntimeError) as exc:
        return Outcome(BLOCK, stderr=f"CodeHealth gate could not run ({exc}). Fix the cause before continuing.")
    if summary["quality_gate"] == "passed":
        return Outcome()
    return Outcome(BLOCK, stderr=_format_failure(summary)[:MAX_CONTEXT])


def _format_failure(summary: dict) -> str:
    lines = ["CodeHealth quality gate failed. Fix these before continuing (do not bypass the gate):"]
    for f in summary["files"]:
        if f["verdict"] in ("stable", "improved", "removed"):
            continue
        lines.append(f"{f['path']}: {f['verdict']} ({f.get('old_score')} -> {f.get('new_score')})")
        lines.extend(f"  - new {n['smell']} in {n.get('function') or 'file'}: {n.get('message', '')}" for n in f.get("new_findings", []))
        lines.extend(f"  - worse {w['smell']} in {w.get('function') or 'file'}: {w['old']} -> {w['new']}" for w in f.get("worsened", []))
        if f.get("error"):
            lines.append(f"  - error: {f['error']}")
    return "\n".join(lines)


def main(stdin=None, env: dict[str, str] | None = None) -> int:
    raw = (stdin or sys.stdin).read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        print("codehealth hook: stdin is not JSON", file=sys.stderr)
        return ALLOW
    outcome = handle(event, dict(os.environ) if env is None else env)
    if outcome.stdout:
        print(outcome.stdout)
    if outcome.stderr:
        print(outcome.stderr, file=sys.stderr)
    return outcome.code
