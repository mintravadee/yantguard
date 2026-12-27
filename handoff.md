# YantGuard handoff

December 27, 2026 · `dev` at `203b9c3` (version 0.4.0)

All pull requests are merged. The items below are what is left to review, decide, test, or build.

## Do first

1. **Gemini introductory prices end on December 31, 2026.** `app/governance/pricing_defaults.py` says `gemini-3.6-flash` and `gemini-3.7-flash` then change from 0.75 / 3.75 to 1.50 / 7.50 USD per million tokens. The new price for `gemini-3.8-flash` is not recorded. No price change is scheduled in the code, so costs and budgets will be too low from January 1 unless an admin updates the prices. Check Google's pricing page first.
2. **Record the missing reviews.** #48, #50, and #51 were merged with no review recorded on GitHub. `AGENTS.md` section 5 requires approval from the other member.
3. **Run the Windows checks below** before `dev` goes to `main`.
4. **Decide the saved-chat rule** (see "Decisions needed").

## Merged since the last handoff

| PR | Result |
| --- | --- |
| #48 | Models with no price are blocked. Budget checks fail closed. Requests store the price version they used. Budget limits are compared without float drift. |
| #49 | Fixed the import order that made lint fail on `dev`. |
| #50 | `AGENTS.md` v0.4.1.2: only humans are listed as commit authors. |
| #51 | Combined Jin's 0.4.0 work (#45) with `dev`: new dashboard, YantChat saved chats, custom filter rules, Settings, and backup. |

#51 resolved conflicts in `app/dashboard/static/dashboard.js`, `app/governance/providers.py`, and `tests/test_providers.py`.

## Decisions needed (Min and Jin)

- **Saved chats.** `AGENTS.md` section 6 says never to store raw prompt text. YantChat saves titles, questions, and answers encrypted, and only the owner can open them. Agree on an exception or change the feature. Points to settle:
  - The saved text is the original, before the security filter masks it.
  - Masking before storage and deletion after 30 days without activity were proposed but are not built.
  - A backup folder can hold both the database and `secret.key`. Anyone with that folder can read the chats.
- **`SPEC.md` section 4.1:** #2 (reference price sync), #3 (subscription and quota tracking), and #5 (roles that may edit prices) are still pending.
- **`prices.json` priority.** Its prices are stored with the source `prices_json`, which `SPEC.md` section 3.3 does not list. A changed file also replaces a price set in the dashboard, while PR-04 says the admin price wins.

## Open work

| Issue | What is left |
| --- | --- |
| #16 | When a provider returns no token usage, it is recorded as 0 instead of unknown. Costs are stored as `REAL`. |
| #17 | The code and tests for blocking unknown prices, storing price versions, and preserving past costs are merged. Check each acceptance criterion, then close or update the issue. |
| #18 | Reference price sync and its approval page |
| #41 | Free-tier and billing modes |
| #46 | Record the department with each request |
| #47 | Check outbound filtering against the acceptance criteria and complete the admin audit trail |
| #13, #37, #38, #39 | macOS packaging, installer, shared projects, name and place detection |

Not tracked in an issue of their own:

- Extra Gemini and Groq accounts, such as `gemini-2`, get no built-in price. Their requests are now blocked until an admin sets one.
- The dashboard and YantChat label costs as list prices. `SPEC.md` PR-09 asks for "estimated".
- There is no regression test that a `prompt` of the wrong type returns 422 and is logged once (#7). Only `provider` is covered.

## Windows checks for Jin

CI passed on Windows for #48, #50, and #51. It does not cover the built apps. Record the commit, commands, and results on the pull request.

| Check | Steps | Expected |
| --- | --- | --- |
| Desktop build (#51) | Run `.\scripts\build_desktop.bat`. Open `YantGuard.exe`, then `YantChat.exe`, in `.\dist\YantGuard\`. | Both windows open. |
| Backup (#51) | Make a backup in Settings. | A dated folder in `backups` has `yantguard.db` and `secret.key`. There is no key file if `YANTGUARD_SECRET_KEY` is set. |
| Saved chats (#51) | Save, rename, and delete a chat. Restart YantChat and open a saved one. | Changes are kept after the restart. |
| Provider edit (#51) | Change the model or key of a second account for the same provider. | The label and provider type stay the same. The old test result is cleared. |
| Old database (#48) | Start the app with a copy of an older database. | The app starts and the old requests are still listed. |
| Model with no price (#48) | Send a request to a model with no price. | HTTP 403. Nothing is sent to the provider. |

## Verification

December 27, 2026, on macOS, with the code at `203b9c3`:

- `.venv/bin/python -m pytest -q`: 475 passed.
- `.venv/bin/python -m ruff check .`: all checks passed.
- Not run: live provider calls and the desktop build.

## Branches

`min` and `jin` have no commits that `dev` does not have, but both are behind it. Update each one before starting new work:

```bash
git fetch origin
git merge --ff-only origin/dev
```
