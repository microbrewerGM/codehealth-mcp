---
name: setup-repo
description: Prepare a repository for CodeHealth - git baseline commit, agent instructions, optional rules file and a starting score. Use when starting a new project, when the user asks to add CodeHealth to a repo, or when the CodeHealth gate reports that a repository has no commits.
---

# Set up a repository for CodeHealth

The CodeHealth gate compares the working tree with `HEAD`. A repository needs a
git history and the agent instructions below before the gate is useful.

## Steps

1. **Find the repository root.** Run `git rev-parse --show-toplevel`. If the
   folder is not a git repository, ask the user before running `git init -b main`
   (never initialize inside another repository or in the home folder).
2. **Ignore build and vendor output.** Make sure `.gitignore` covers the
   ecosystem's dependency and build folders (for example `node_modules/`,
   `.venv/`, `dist/`, `build/`) so the gate does not analyze them.
3. **Add agent instructions.** If `CLAUDE.md` at the root has no
   "Code Health" section, append this one:

   ```markdown
   ## Code Health (codehealth plugin)
   - Before editing a source file, call `code_health_review` on it (absolute path) and note its score and findings.
   - After editing, review it again. The score must not drop and no new smell may appear in a function you touched.
     Fix findings with small refactorings (extract function, flatten nesting, simplify conditionals);
     never disable rules or raise thresholds to pass.
   - Before every commit, call `pre_commit_code_health_safeguard` with the repository root.
   - Hooks enforce the same gate on `git commit`, `git push` and the end of each turn. Do not work around it.
   ```
4. **Record a baseline.** If the repository has no commits, or existing files
   were never committed, untracked files count as new code and every finding in
   them fails the gate. Ask the user to make the baseline commit **in their own
   terminal** (`git add -A && git commit -m "chore: baseline"`): the gate blocks
   Claude's own commit of existing code by design, and the user deciding to
   accept today's code as the baseline is the point.
5. **Rules (optional).** Only when the user asks to tune thresholds: call
   `rules_config_list_thresholds`, then `rules_config_set_threshold` or
   `rules_config_set_rule`, then `rules_config_validate`. Commit the rules file.
6. **Report the starting point.** Run `codehealth score .` or call
   `code_health_score` on the main source files, and summarize the scores and
   the lowest-scoring files for the user.
