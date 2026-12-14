# Hourly lead update bot

Posts the "Centric (CRM Data)" hourly table to Telegram. Each post covers today (IST) up to the start
of the current hour: a post at 11:02 shows 12AM-9AM, 09AM-10AM and 10AM-11AM, and the rest stay blank.

**Where the numbers come from** (`DATA_SOURCE` in `.env`):

- `metabase` (default): the bot logs in to Metabase as you and runs the saved question
  *hourly lead conversion* (Sahil / telegram reports, id 2443), plus one COUNT on the Leads_Analysis
  model (id 1717) for "Total converted lead (today)". No database password needed.
- `database`: reads the centric-crm PostgreSQL database directly with the same rules
  (needs a database login and network access to the database).

## What each number means

| Column | Rule |
| --- | --- |
| Total leads | distinct leads, by the IST hour of `date_of_lead` |
| Total First Trade | distinct `zynixx_client_id`, `closure_reason = 'converted'`, by the IST hour of `converted_at`, tag not `Old Portal_1YT` |
| Sales / Pull back Referrals | the same, only `lead_source_1 = 'Referral (HOT)'`, by pool (Sales / Pullback) |
| Unknown Referral | referral first trades that are neither Sales nor Pullback pool |
| Total Trade row | the sum of the rows above it |
| Total converted lead (today) | leads that came in today **and** converted today (same converted rules) |

## Setup in Ubuntu (WSL)

1. **Install**

   ```bash
   sudo apt install -y unzip python3-venv
   cd ~ && unzip -o /mnt/c/Users/Administrator/Downloads/hourly_lead_bot.zip
   cd ~/lead_bot
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Telegram bot**
   - In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
   - Add the bot to the group. In the group, send `/start@YourBotName`.
   - Open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy the `"chat":{"id": ...}` number
     (group ids start with `-100`).

3. **Settings:** `cp .env.example .env` then `nano .env`
   - `METABASE_URL`: the address in your browser when Metabase is open, only up to the domain,
     e.g. `https://metabase.yourcompany.com` (no `/dashboard/...` part).
   - `METABASE_USERNAME` / `METABASE_PASSWORD`: the email and password you sign in to Metabase with.
     Put the password in single quotes if it has `#`, `$` or a space.
   - If you sign in to Metabase with Google, ask an admin for an API key
     (Admin settings → Authentication → API keys), put it in `METABASE_API_KEY`, and leave the password empty.
   - The account (or the API key's group) must be able to run question 2443 and write SQL on centric-crm.
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` from step 2.
   - Save with Ctrl+O, Enter, then Ctrl+X.

4. **Test without posting**

   ```bash
   python hourly_lead_bot.py --once --dry-run
   explorer.exe reports
   ```

   Compare the PNG with the Metabase question for today's date.
   To rebuild an earlier hour: `python hourly_lead_bot.py --once --dry-run --at "2026-12-12 11:00"`.

5. **Post one for real:** `python hourly_lead_bot.py --once`

## Running it every hour

**Option A: tmux (quick).**

```bash
tmux new -s leadbot
cd ~/lead_bot && source .venv/bin/activate
python hourly_lead_bot.py --loop
```

Ctrl+B then D leaves it running; `tmux attach -t leadbot` brings it back. WSL stops when every Ubuntu
window is closed, so keep one open.

**Option B: Windows Task Scheduler (permanent).** It starts Ubuntu for each run.

1. In PowerShell, `wsl -l -v` shows your distro name (e.g. `Ubuntu`).
2. Task Scheduler → Create Task. Choose **Run only when user is logged on**.
3. Trigger: **Daily** at **9:02 AM**, **Repeat task every 1 hour for a duration of 10 hours**
   (if the PC clock is on Dubai time, 9:02 IST is **7:32 AM**).
4. Action: Program `C:\Windows\System32\wsl.exe`, Arguments
   `-d Ubuntu -e bash -lc "cd ~/lead_bot && .venv/bin/python hourly_lead_bot.py --once"`.
5. Settings: **If the task is already running: Do not start a new instance**.

## Logs and failures

- Every run is written to `logs/bot.log` (`tail -20 ~/lead_bot/logs/bot.log`).
- A failed Telegram call is retried once after 10 seconds.
- If an update fails, the bot logs it and, when `TELEGRAM_ERROR_CHAT_ID` is set, sends you a short
  message. In `--loop` mode the next hour tries again.

| What you see | Fix |
| --- | --- |
| `Missing METABASE_URL in .env` | `.env` isn't next to the script or a value is empty |
| `Metabase login failed (HTTP 401)` | wrong email or password; Google sign-in accounts need `METABASE_API_KEY` |
| `Metabase refused the request (HTTP 403)` | the account or API key can't run that question or SQL on centric-crm |
| `Can't open Metabase question 2443` | wrong `METABASE_CARD_ID`, or no access to the Sahil / telegram reports collection |
| `Max retries exceeded` / `Name or service not known` | wrong `METABASE_URL`, or the PC can't reach Metabase (VPN?) |
| `Telegram said: chat not found` | wrong `TELEGRAM_CHAT_ID`, or the bot isn't in the group |
| `Telegram said: Unauthorized` | wrong or revoked bot token |

## Using the database directly instead

Set `DATA_SOURCE=database` and fill `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`.
Ask for a read-only user:

```sql
CREATE ROLE lead_bot LOGIN PASSWORD 'choose-a-password';
GRANT CONNECT ON DATABASE "your_db_name" TO lead_bot;
GRANT USAGE ON SCHEMA public TO lead_bot;
GRANT SELECT ON leads, sources, user_profiles, customer_trading_profiles,
                user_roles, roles, lead_tag_assignments, lead_tags TO lead_bot;
```
