# Admin dashboard (YantGuard)

Open `/dashboard` (or the YantGuard desktop app). Files: `app/dashboard/static/` (`index.html`, `dashboard.css`, `dashboard.js`, `login.js`).

## Pages (left menu)
- **Monitor:** Overview, Usage (numbers for the period, departments, users, outcomes, models), Security (what the filter caught, editable filter rules, audit entries), Request log.
- **Manage:** People (sign-up requests, users and API keys, email logins, departments, allowed providers and budgets), Providers (add, test, edit, remove AI providers), Price history (every price change), Settings (admins, sign-ups, employee app address, backup, admin activity).
- A red number on **People** counts waiting sign-up requests; **Providers** shows "!" when no AI provider is set up, a provider has a problem, or synced prices need a look.

## Overview
From top to bottom:
1. **Needs attention:** waiting sign-ups (choose a department and press Approve; the first five are listed) and departments over 80% of their budget or past it (**Change limit**). With nothing to do it says "All good". Rejecting a sign-up is done on People.
2. **Four numbers:** spent this month, requests today, success rate, sensitive data caught. "Budgeted" compares only departments that have a limit; money spent by departments without one is named separately. "Today" is the UTC day, so the tile shows the local time it started (07:00 in Bangkok). The daily average starts at the first day with requests in the period.
3. **One chart** with a Cost / Requests switch and the period picker beside it. On the other Monitor pages the same picker sits in the header.
4. **Budgets this month:** fullest first, with **Edit** or **Set limit** on each row. An empty amount removes the limit.

## Usage
Four numbers (cost, requests, tokens, answer time), then:
- **Who uses it:** one ranked list, by department or by user, sorted by cost, requests or tokens. Requests stay attributed to the department the employee belonged to when each request was made. In the all-users view, each employee appears once with their total and a per-department breakdown underneath. Opening a department loads up to 100 top users filtered to that department on the server (`GET /dashboard/api/usage/users`, `USER_LIMIT` in `app/dashboard/routes.py`), and opening an employee from a department opens the Request log filtered to both that employee and that department; opening an employee from All users shows their requests across all departments. The page says when the 100-user limit is reached.
- **AI models:** cost and average answer time of each model.
- **Results:** how requests ended. Green = answered, amber = refused by our own rules, red = a problem at the AI provider. "Budget used up" (our refusal) and "AI provider busy or out of quota" are both HTTP 429; they are told apart by the reason stored in the request log.

## Request log
One line per request, newest first and grouped by day: time, user, result, cost. A line opens for the reason, the AI, department, tokens, time taken and HTTP code. Filters: All / Answered / Not answered, department, user, AI provider, and the period picker in the header. **Show older** adds 50 more while keeping active filters. A result or employee clicked on Usage opens here with matching filters. Message text is not stored in this log. The page reads `GET /dashboard/api/requests` (`request_page()` in `app/governance/analytics.py`).

## People
- **Waiting for approval** appears only when someone is waiting: choose a department and Approve, or Reject.
- **Users:** one line each; search by name, email or department. A line opens for **Reset password** (or **Set up sign-in**), **Change department** and **Turn off access**. Under **More**: API keys, and removing the email sign-in.
- **+ Add user** asks for name, email and department. Yant Guard makes a random password (about 45 bits) and shows it once, in a message to copy and send privately. Only a hash is stored. Tick "This is a program" to get an API key instead; people do not need one.
- Moving someone keeps past requests and spending with the previous department; only new requests count towards the new department. Databases upgraded from versions before per-request department recording are backfilled once using each employee's current department at upgrade time (earlier moves before that upgrade cannot be reconstructed).
- **Departments:** people, allowed AI and budget on one line; open it to change them. "No AI allowed" means nobody there can ask anything. Taking a provider away asks first.

## Providers
- One line each: status, model, cost this month. Statuses: Working, No price set, Not tested yet, No key, and what the last test said (Key rejected, No credit left, Busy or out of quota, Model not found, Too slow, Cannot be reached, Not working). Failed tests and missing prices also show under Needs attention.
- The last test result is stored (`provider_tests`: never a key or an answer) and cleared when the settings change. An answer after a failed test also counts as Working.
- **+ Add provider** has three steps: choose, connect (the key is checked), and finish (model, price, who can use it). Known prices are offered; an unknown price is asked for and never guessed.
- A line opens for Test again, Change key, Model and price, Remove, and who can use it. Saving a metered model without a price asks first, because its requests are blocked.

### Billing mode

Choose **Metered** (default) or **Free tier** in the last step of **Add provider** or in **Model and price**. Check the account and model with the provider first. This setting only changes how YantGuard tracks costs. It cannot change the provider’s bill or enforce its quota. Choosing **Free tier** asks for confirmation, and the admin activity in Settings shows the mode each time a provider is saved.

**Free tier** locks both price fields and hides LiteLLM actions for this model. When every provider is on Free tier, **Sync prices** is switched off. Switching back before saving keeps the rates you typed. Changing the model goes back to **Metered**. YantGuard records reported tokens and shows **No per-token cost**. The request adds nothing to department spending and is allowed even when the budget is used up. Access rules and security checks still apply. Previous charges stay in the monthly total.

### Model prices
- One line for each provider: the model it uses and the price in use per 1M tokens. **See other models** opens LiteLLM's public model list in a new tab.
- **Sync prices** downloads LiteLLM's public price list and compares it with the prices in use. The list is not official, and nothing changes until an admin chooses a synced price.
- **Apply LiteLLM price** is on every metered line that has a price in the list, unless that price is already in use. **Stop using LiteLLM price** goes back to the price used before, and says first which price that is. An own price that was removed does not come back: the built-in price is used, and a model without one is blocked until an admin sets a price.
- When a built-in or synced price differs from the list, the line also shows the new price, and **Reject** keeps the old one. Every change shows its percentage for input and output. The sign says whether the price goes up or down, and the colour says how large the change is (table below). After **Reject** or **Stop using LiteLLM price** the synced price can still be chosen without another sync. "Long prompts cost more than this" means the list has a higher price for long prompts. Only the normal price is used, so those costs can be shown too low.
- A built-in price is marked "(built-in price, may be outdated)", here and in the provider's details. It is used when a model has no own or synced price, also after an admin removed theirs.
- A price an admin entered is marked "(your price)". A sync never replaces, flags or compares it. The synced price is only shown in the confirmation after **Apply LiteLLM price**.
- When the list does not have the model, or has no usable price for it (0, incomplete or conflicting), the line says so. **Keep using** warns first, keeps the price and reminds again after 30 days. **Change model or price** opens the provider's window. A model without any price stays blocked.
- Colours of a price change. They help to choose what to check first and do not say that a price is right:

  | Colour | Price goes up | Price goes down | Why the limit is there |
  | --- | --- | --- | --- |
  | Green | below 25% | below 20% | With the same usage, a department below its 80% budget warning stays within its budget. |
  | Yellow | 25% to 100% | 20% to 50% | A rise of 25% can take a department at the 80% warning to 100%. |
  | Orange | above 100%, below 900% | above 50%, below 90% | More than 2 times higher or lower. |
  | Red | 900% or more | 90% or more | 10 times or more. It may be a wrong unit or a moved decimal point. |

- Needs attention lists new prices waiting for review, models missing from the list, and a last sync older than 30 days. It only looks at the models in use.
- Every sync, approval, rejection, cancellation and "Keep using" is in the admin activity. API: `GET /dashboard/api/prices`, and `POST` to `/prices/sync`, `/prices/{id}/approve`, `/prices/{id}/reject`, `/prices/{id}/cancel` and `/prices/{id}/keep`.

## Price history
- Every price change, newest first unless you choose another order: when, model and provider, old price, new price, type (Your price, Synced price or Built-in price) and who did it. Nothing can be edited here.
- **Period** shows All time, Today, or the last 7, 30 or 365 days, in the time zone of the computer. **Newest first** / **Oldest first** sorts by date; a column title sorts by that column.
- Models and providers that are no longer used stay in the list. The built-in prices a new install starts with are not changes; they appear as the old price when they are replaced.
- "No price" means the price ended without another one, so requests to that model were blocked. "By" is "-" for prices imported from a file, and when an own price was cleared without another one; the admin activity in Settings still shows who saved the provider.
- The page reads `GET /dashboard/api/price-history` (`price_changes()` in `app/governance/pricing_versions.py`) and lists the newest 1,000 changes. Search and Period only look at those.

## Security
- **Filter status:** on, or a red warning when `YANTGUARD_FILTER=false` switches it off for the whole server. The Overview shows the same warning.
- **What to look for:** each kind of data with **Hide** (`mask`), **Stop** (`block`) or **Off**. A stricter choice is saved at once; a weaker one asks first. Kinds and patterns are defined in `app/governance/security.py`; the plain names shown here are in `RULE_TEXT` in `dashboard.js`.
- **+ Add, your own words or codes:** a name and one word or code per line. `#` is any digit (`EMP-#####`). Upper and lower case do not matter. English words match only as whole words; Thai words match anywhere, because Thai has no spaces between words. Misspellings are not found. Names use English letters because they travel in an HTTP header; the words can be in any language. At most 20 rules of 50 words. A Stop word is looked for in the original message, so it also counts inside something that would be hidden.
- **+ Add, ready-made types:** private keys, login tokens (JWT), database addresses with a password, IBANs, and IPv4 addresses. They are off until added, and go back behind **+ Add** when switched off.
- **Try it:** shows what the filter would do with a sample. Nothing is sent to an AI, saved or logged. The dialog tries a rule before it is saved.
- The words are stored as plain text in the database (`custom_rules`), so protect the database file if they are confidential. The admin activity log keeps only the rule's name.
- **Recent activity:** the last 20 audit entries as sentences. Only counts are stored, never the values.

## Less text
Explanations sit behind small **?** buttons next to headings (hover or click). Adding things is done with buttons and small dialogs: **+ Add user** and **+ Add department**. A new install shows a three-step **Get started** card on the Overview (provider, department, user); it disappears when all three are done. Empty lists show a button for the next step.

## Tables
The Price history table has sortable headers (click twice to reverse), a search box, and choices for period and order, and opens 25 rows at a time ("Show more"). They survive a refresh of the data.

## Safety and feedback
- Everything that takes something away (access, a provider, a key, a password, a sign-up request) asks first in a dialog (Cancel is the default; Esc cancels).
- Results appear as toasts at the bottom right: good ones fade after a few seconds, problems stay until clicked.

## Look
**Account menu** (your name, bottom left; top right in a narrow window): open YantChat, dark mode, change password, sign out. Esc or a click outside closes it.

Light or dark mode: the switch in the account menu changes and remembers the choice in this browser (`localStorage` key `yg_theme`); without a choice the system setting is followed. The login page uses the same choice. Under 860 px wide the menu becomes a strip on top and tables scroll sideways.

The page never uses inline scripts or styles and builds all text with `textContent` (a test checks this).

## Settings

- **Admins:** all admins have the same rights. **+ Add admin** and **Reset password** show a new random password once. Resetting or removing an admin signs them out at once. You cannot remove yourself, and the last admin cannot be removed.
- **Forgot the password and there is no other admin?** On the Yant Guard computer run `scripts\admin.bat` and choose "Forgot the dashboard password? Reset it".
- **Sign-ups:** On/Off, and an optional company email domain. Works at once and wins over `.env`. The domain also applies to emails an admin enters.
- **Employee app:** the address for YantChat on other computers. It only works when Yant Guard was started with `--share`. The address is a best guess when the computer has several networks.
- **Admin activity:** the last 50 actions. Passwords and keys are never written there.

## Backup and restore

**Back up now** saves a dated folder in `backups`, next to the database (usually `%LOCALAPPDATA%\YantGuard\data\backups`), with `yantguard.db` and `secret.key`. It is safe while people are working. Backups are not made automatically and old ones are not deleted.

- Copy the folder to another disk. A backup on the same disk does not help when the disk breaks.
- Keep it safe: whoever has both files can read the saved provider keys and chats.
- When the key comes from `YANTGUARD_SECRET_KEY`, it is not in the backup. Keep that value yourself.

To restore:

1. Close Yant Guard.
2. In the data folder, move `yantguard.db`, `yantguard.db-wal`, `yantguard.db-shm` (the last two may not exist) and `secret.key` to another folder. Do not delete them yet.
3. Copy `yantguard.db` and `secret.key` from the backup into the data folder.
4. Start Yant Guard, sign in, and test a provider. Everything after the backup was made is gone.
