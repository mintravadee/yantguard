# Git Merge, Conflict, and Release Flow

Read this file before merging PRs, resolving conflicts, running `merge-check`, or promoting `dev` to `main`. Core rules in `AGENTS.md` (especially §3 Pre-approval gate and §4 Windows baseline) always apply.

## 1. `merge-check` 3-step flow (`origin/dev` + `jin` only)

Use `merge-check` **only** when combining `origin/dev` and `jin` after Jin finishes his work on `jin`. One combine at a time; owned by Min (Jin does not push to it). If `min` also has finished work ready, merge `min → dev` first; unfinished work on `min` can continue without freezing `min`.

1. **Update and combine:** Run `git fetch origin`, then on `merge-check` run `git merge --ff-only origin/dev`. If either fails, STOP and report. Compare `git rev-parse HEAD` and `git rev-parse origin/dev`; if they differ, STOP and report `git log --oneline origin/dev..HEAD`. When they match, merge `origin/jin` (or local `jin` if up to date) into `merge-check` and resolve conflicts here (section 4).
2. **Fix and test locally on `merge-check`:** Run tests and `ruff check .`.
3. **CI, then merge:** Push `merge-check` and open a Draft PR `merge-check → dev`. CI must pass 3/3. If it fails, fix on `merge-check` and push again. When green and reviewed, mark ready and merge into `dev` using a regular **Merge commit**.

**Additional `merge-check` rules:**
- **Windows test fails (step 2 or 3):** Windows-specific and not part of Min's task → Jin fixes on `fix/<name>` and Min merges it into `merge-check`. Otherwise (Min's task/files) → Min fixes on `merge-check`.
- NEVER leave unfinished work on `merge-check`: finish the PR into `dev`, or reset to `dev` only with explicit user approval naming the command.

## 2. Standalone PRs, `fix/...`, sync, and preventing long conflicts

- **Standalone PRs** (`min → dev`, `fix/...`, `feat/...`, `docs/...`, `chore/...`): resolve conflicts on the PR's own branch (`git fetch origin`, `git merge origin/dev`, resolve, test, push). Never move them to `merge-check`.
- **Unmerged personal `fix/...` branch:** branch from the personal branch; once verified (including by Jin on Windows if pushed for testing), run `git merge --ff-only fix/<name>` back into the personal branch (or regular merge if it moved), then delete the branch only with explicit approval naming the branch. Throw away failed fix attempts by deleting the fix branch (with approval).
- **Sync before starting & after merge into `dev`:** update `min`, `jin`, and `merge-check` with `git fetch origin` then `git merge --ff-only origin/dev` (use `git merge origin/dev` and say so if fast-forward refuses). Syncing before starting a work session keeps slower branches from drifting far behind `dev`.
- **Avoid big conflicts:** keep PRs small and merge `min → dev` frequently; put new features in dedicated modules with small hooks in large shared files (`dashboard.js`, `routes.py`, `app.js`), and avoid rearranging unrelated code while the other member has unmerged work.
- **Large structural changes** (e.g., reorganising for Windows): both members merge open work first; the other avoids those files meanwhile.
- **Branch deletion:** short branches with a merged PR are deleted automatically by GitHub. Deleting a local branch, or a remote branch without a PR, requires explicit user approval naming the branch.

## 3. Pre-merge checklist

1. `git status` clean; `git fetch origin`.
2. List files changed by the PR and by `dev` since the branch point. Overlap = conflict risk; name the files.
3. Only if step 2 found overlapping files (and after `"Approve"` per `AGENTS.md` §3): dry run in a separate clone or worktree — `git merge --no-commit --no-ff <pr-branch>`, `git status`, then `git merge --abort`. NEVER leave a dry run half-finished.
4. `git diff --stat` on the PR: equal added/removed lines across many files = suspected line-ending churn: STOP.
5. Confirm test results are recorded. If the branch is more than ~2 days behind `dev`, ask the author to merge `dev` into it first.

## 4. Merge conflicts

1. Explain **what** conflicts and **why**, per file, in simple words.
2. Show what each side does (Jin's side / Min's side) **before** proposing a resolution.
3. Default: merge both sides so each keeps its intent. Choosing one side wholesale is the last resort:
   - Windows/OS-specific code: keep Jin's side unless he agrees otherwise.
   - General backend logic: compare both against `SPEC.md` and the issue. Take the newer version only if clearly an update of the same work (confirm with its author); keep both if different features; STOP and ask if intent is unclear. NEVER silently drop either side's work.
4. Wait for `"Approve"` before writing the resolution; then run tests and `ruff check .`.
5. Escalate to Jin when conflicts touch Windows-specific code (`*.bat`, `*.ps1`, `desktop/yantguard.spec`, OS paths, OS-specific libraries).
6. If conflicts affect **more than 2 files** or a **hot file** (`app/governance/db.py`, `app/governance/providers.py`, `app/governance/request_log.py`, `app/dashboard/routes.py`, `app/dashboard/static/dashboard.js`, `app/userapp/static/app.js`, `desktop/yantguard_desktop.py`, `requirements/*.txt`, `SPEC.md`, `AGENTS.md`), Jin reads the resolution diff and runs tests on Windows BEFORE merging into `dev`.
7. Record `"conflict resolved"` and the affected files in the PR.

## 5. Windows check summary & checklist (after every merge)

After every `merge-check` combine or PR merged into `dev`, give Min a **Windows check summary** to review with Jin:
- For each item: (1) function/feature with `file:line`, (2) exact commands/steps on Windows, (3) expected result, (4) why a Windows check is needed.
- If the PR is a `macOS/shared` change with a **Windows test note**, add its check item to the **Windows checklist** (kept by Min, not in the repo). Jin follows the Windows test note in the PR and records the result there, so he can batch-test before `dev → main`.
- If nothing touches Windows, say **"No Windows check needed"** and why.
- Always end with a **Jin sync** reminder: on `jin`, run `git fetch origin` then `git merge --ff-only origin/dev` (or regular merge if it refuses).

## 6. Windows verification on `dev` → `main`

- Nothing goes from `dev` to `main` until CI is green for that content, **every pending item on the Windows checklist (all Windows test notes)** has Jin's recorded result, and Jin has run the desktop build + a real run on Windows and recorded command and result.
- If `dev` is broken on Windows: Jin opens an issue labelled `windows-broken` at once. Fixing it is shared responsibility — whoever takes it says so in the issue.
- Do not start new work from a broken `dev`. If not fixed soon (team decides case by case), revert the merge commit only with explicit confirmation naming `git revert <sha>`. A Windows fix must keep the Windows baseline (no removing/weakening Windows scripts or tests).

## 7. GitHub branch protection reference

- `dev`: Ruleset requires PR + CI 3/3 (`Lint (Ubuntu)`, `Test (macos-latest)`, `Test (windows-latest)`).
- `min`, `jin`, `merge-check`: Ruleset enables **Restrict deletions** + **Block force pushes** only. Do NOT block direct pushes (PRs into them are not used).
