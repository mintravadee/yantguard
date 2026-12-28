# YantGuard handoff

December 28, 2026 · `dev` at `a688765` (version 0.4.0)

#56 (a test for #17) is open. The items below are what is left to review, decide, test, or build.

## Do first

1. **Record the missing reviews.** #48 and #50 to #55 were merged with no review recorded on GitHub. `AGENTS.md` section 5 requires approval from the other member.
2. **Run the Windows checks below** before `dev` goes to `main`.
3. **Test the YantChat window for #55** on Windows (Jin) and macOS (Min). No result is recorded on the pull request.
4. **Clear the old test chats.** #55 does not mask chats that were already saved. On each computer, use **Delete all my chats** in every test account and remove old folders in `backups` that are not needed. Do not delete `yantguard.db`: it also holds providers, keys, users, and budgets.

## Merged since the last handoff

| PR | Result |
| --- | --- |
| #48 | Models with no price are blocked. Budget checks fail closed. Requests store the price version they used. Budget limits are compared without float drift. |
| #49 | Fixed the import order that made lint fail on `dev`. |
| #50 | `AGENTS.md` v0.4.1.2: only humans are listed as commit authors. |
| #51 | Combined Jin's 0.4.0 work (#45) with `dev`: new dashboard, YantChat saved chats, custom filter rules, Settings, and backup. |
| #52 | Updated `SPEC.md` and this file for 0.4.0. |
| #53 | Token counts that a provider does not report are recorded as unknown, not 0 (part 1 of #16). |
| #54 | Drafted the choice between 10 and 12 stored decimal places in `SPEC.md` PR-08. |
| #55 | Saved chats are masked before saving and deleted 30 days after the last message, with a pop-up and warnings in YantChat. Long first messages are now saved. |

#51 resolved conflicts in `app/dashboard/static/dashboard.js`, `app/governance/providers.py`, and `tests/test_providers.py`.

## Decisions needed (Min and Jin)

- **Stored decimal places.** Choose 10 or 12 (`SPEC.md` section 4.1 #6).
- **Gemini prices: deferred.** Discuss at the end of January 2027. There are no real users yet, so the prices stay as they are for now. The code notes that introductory prices end on December 31, 2026, so costs may be shown too low after that. Discuss sooner if real users start earlier.
- **`SPEC.md` section 4.1:** #2 (reference price sync), #3 (subscription and quota tracking), and #5 (roles that may edit prices) are still pending.
- **`prices.json` priority.** Its prices are stored with the source `prices_json`, which `SPEC.md` section 3.3 does not list. A changed file also replaces a price set in the dashboard, while PR-04 says the admin price wins.

## Open work

| Issue | What is left |
| --- | --- |
| #16 | Costs are stored as `REAL`, not exact decimals. Requests with unknown token usage are left out of the budget. |
| #17 | The code and tests for blocking unknown prices, storing price versions, and preserving past costs are merged. Check each acceptance criterion, then close or update the issue. |
| #18 | Reference price sync and its approval page |
| #41 | Free-tier and billing modes |
| #46 | Record the department with each request |
| #47 | Check outbound filtering against the acceptance criteria and complete the admin audit trail |
| #13, #37, #38, #39 | macOS packaging, installer, shared projects, name and place detection |

Decided: saved chats follow `AGENTS.md` section 6. Limits that remain:

- The filter cannot detect names and addresses (#39), and a rule added later does not change chats that are already saved.
- A backup folder can hold both the database and `secret.key`. Anyone with that folder can read the chats in it, also after they are deleted from the app.

Not tracked in an issue of their own:

- Extra Gemini and Groq accounts, such as `gemini-2`, get no built-in price. Their requests are now blocked until an admin sets one.
- The dashboard and YantChat label costs as list prices. `SPEC.md` PR-09 asks for "estimated".
- There is no regression test that a `prompt` of the wrong type returns 422 and is logged once (#7). Only `provider` is covered.

## Windows checks for Jin

CI passed on Windows for #48, #50, #51, and #55. It does not cover the built apps. Record the commit, commands, and results on the pull request.

| Check | Steps | Expected |
| --- | --- | --- |
| Desktop build (#51) | Run `.\scripts\build_desktop.bat`. Open `YantGuard.exe`, then `YantChat.exe`, in `.\dist\YantGuard\`. | Both windows open. |
| Backup (#51) | Make a backup in Settings. | A dated folder in `backups` has `yantguard.db` and `secret.key`. There is no key file if `YANTGUARD_SECRET_KEY` is set. |
| Saved chats (#51) | Save, rename, and delete a chat. Restart YantChat and open a saved one. | Changes are kept after the restart. |
| Chat pop-up (#55) | Send the first message of a new chat. Press Esc while the answer is loading. | The pop-up appears. Esc closes it and does not stop the answer. |
| Chat masking (#55) | Send a message with an email address. Restart YantChat and open that chat. | The chat shows `[EMAIL]`. |
| Chat deletion (#55) | Make a backup, then restart the server. | Chats with a message in the last 30 days are still there. Older ones are gone. |
| Provider edit (#51) | Change the model or key of a second account for the same provider. | The label and provider type stay the same. The old test result is cleared. |
| Old database (#48) | Start the app with a copy of an older database. | The app starts and the old requests are still listed. |
| Model with no price (#48) | Send a request to a model with no price. | HTTP 403. Nothing is sent to the provider. |

## Verification

December 28, 2026, on macOS, with the code of #55:

- `.venv/bin/python -m pytest -q`: 508 passed, run as four parallel parts. CI also passed 508 on macOS and Windows.
- `.venv/bin/python -m ruff check .`: all checks passed.
- The YantChat page was checked in Chrome with simulated AI answers.
- Not run: live provider calls and the desktop build.

## Branches

`min` and `jin` have no commits that `dev` does not have, but both are behind it. Update each one before starting new work:

```bash
git fetch origin
git merge --ff-only origin/dev
```
