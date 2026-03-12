# QA Automation AI Agent

Automatically generates professional QA test cases from Figma design files using **Claude Opus 4.6**. Exports colour-coded Excel sheets and sends Slack notifications when done.

```
Figma URL / Design Files  →  Claude Opus 4.6  →  Excel (.xlsx)  →  Slack Upload
```

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [Bot Management — Start / Stop / Restart / Logs](#bot-management)
- [Running the CLI Agent](#running-the-cli-agent)
- [Slack Bot Commands](#slack-bot-commands)
- [Project Structure](#project-structure)
- [Design File Formats](#design-file-formats)
- [Troubleshooting](#troubleshooting)

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.9+ | `python3 --version` |
| Claude Code CLI | `npm install -g @anthropic-ai/claude-code` |
| Slack Bot Token | `xoxb-...` from api.slack.com/apps |
| Slack App Token | `xapp-...` — required for Socket Mode |
| Figma API Key | Account Settings → Personal Access Tokens |

---

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:

```env
# Slack (required for bot)
SLACK_TOKEN=xoxb-your-bot-token
SLACK_APP_TOKEN=xapp-your-app-token
SLACK_CHANNEL=U09XXXXXXX          # your Slack Member ID

# Figma (optional — users can enter their own key via bot)
FIGMA_API_KEY=

# Anthropic (optional — only if you want paid SDK mode)
# ANTHROPIC_API_KEY=sk-ant-...
```

### 3. Slack App configuration

Go to [api.slack.com/apps](https://api.slack.com/apps) → your app:

**OAuth & Permissions → Bot Token Scopes:**
```
chat:write
files:write
im:history
im:read
channels:history
groups:history
app_mentions:read
```

**Event Subscriptions → Subscribe to bot events:**
```
app_mention
message.im
message.channels
message.groups
```

**Settings → Socket Mode:** Enable, generate App-Level Token with `connections:write`

After any scope/event change → **OAuth & Permissions → Reinstall to Workspace**

---

## Bot Management

> **All commands must be run from the project directory:**
> ```bash
> cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
> ```

---

### Quick Reference

| Task | Command |
|---|---|
| Start bot (foreground) | `python3 slack_bot.py` |
| Start bot (background) | `nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 & echo "PID: $!"` |
| Check if running | `pgrep -fl slack_bot.py` |
| Stop bot | `pkill -f slack_bot.py` |
| Restart bot | `pkill -f slack_bot.py && sleep 1 && nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 & echo "PID: $!"` |
| Live logs | `tail -f /tmp/qaagent-bot.log` |
| Last 50 log lines | `tail -50 /tmp/qaagent-bot.log` |
| Filter errors | `grep "ERROR\|WARNING" /tmp/qaagent-bot.log` |
| Filter pipeline | `grep "PIPELINE" /tmp/qaagent-bot.log` |
| Kill duplicate instances | `pkill -f slack_bot.py` (kills all), then start once |

---

### 1. Start the Bot

**Option A — Foreground** (you see logs directly in terminal, bot stops when terminal closes):

```bash
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
python3 slack_bot.py
```

**Option B — Background with logs** (bot keeps running after terminal closes, recommended):

```bash
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
echo "Bot PID: $!"
```

You should see:
```
Bot PID: 12345
```

The bot is now running in the background. Close the terminal — it stays alive.

---

### 2. Check if the Bot is Running

```bash
pgrep -fl slack_bot.py
```

**Running — you will see output like:**
```
92345 /usr/bin/python3 slack_bot.py
```

**Not running — you will see:**
```
(no output)
```

**Duplicate instances detected — if you see multiple lines:**
```
4889 /usr/bin/python3 slack_bot.py
6379 /usr/bin/python3 slack_bot.py
7504 /usr/bin/python3 slack_bot.py
```
Kill all and start fresh (see section below).

---

### 3. Stop the Bot

```bash
pkill -f slack_bot.py
```

Verify it stopped:
```bash
pgrep -fl slack_bot.py || echo "Bot stopped"
```

---

### 4. Restart the Bot

```bash
pkill -f slack_bot.py
sleep 1
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
echo "Bot PID: $!"
```

---

### 5. Kill Duplicate Instances

If you accidentally started the bot multiple times, `pkill` kills all of them at once:

```bash
pkill -f slack_bot.py
sleep 1
# Confirm all gone
pgrep -fl slack_bot.py || echo "All instances stopped"
# Start one clean instance
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
echo "Bot PID: $!"
```

---

### 6. View Live Logs

Stream logs in real time (press `Ctrl+C` to stop watching):

```bash
tail -f /tmp/qaagent-bot.log
```

View last 50 lines:

```bash
tail -50 /tmp/qaagent-bot.log
```

View all logs from the beginning:

```bash
cat /tmp/qaagent-bot.log
```

---

### 7. Filter Logs

Filter by a specific user (replace with the actual Slack member ID):

```bash
grep "U09GDSTA9QA" /tmp/qaagent-bot.log
```

Show only errors and warnings:

```bash
grep "ERROR\|WARNING" /tmp/qaagent-bot.log
```

Show only pipeline activity (test case generation events):

```bash
grep "PIPELINE" /tmp/qaagent-bot.log
```

Show only file uploads:

```bash
grep "UPLOAD\|upload" /tmp/qaagent-bot.log
```

---

### 8. Clear Logs and Restart Fresh

```bash
pkill -f slack_bot.py
> /tmp/qaagent-bot.log
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
tail -f /tmp/qaagent-bot.log
```

---

### Sample Log Output

```
13:43:29  INFO   Bot user ID: U0AKHFPTE1J  (qaagent)
13:43:30  INFO   ⚡️ Bolt app is running!
13:43:30  INFO   A new session has been established
16:26:55  INFO   EVENT  type=message  user=U09GDSTA9QA  text='generate test cases'
16:26:55  INFO   ROUTE  user=U09GDSTA9QA  state=IDLE
16:27:28  INFO   Saved Figma API key for user U09GDSTA9QA
16:44:30  INFO   PIPELINE START  user=U09GDSTA9QA  release=v3.4.0  file=8RJ9EQC
16:44:31  INFO   ✅ Design analysed: Our App  →  50 components
16:47:10  INFO   PIPELINE END  duration=160s  test_cases=48
16:47:12  INFO   UPLOAD SUCCESS  file=v340_Ready_for_DEV_test_cases.xlsx
```

---

### Why Did the Bot Stop?

The bot runs as a regular process on your Mac. It stops when:

| Cause | Fix |
|---|---|
| You closed the terminal window | Use background mode (`nohup ... &`) instead of foreground |
| Mac restarted or shut down | Start the bot again after boot |
| A Python error crashed the bot | Check logs: `tail -50 /tmp/qaagent-bot.log`, fix the error, restart |
| Slack connection dropped | Bot auto-reconnects — if it doesn't, restart it |

> The bot does **NOT** stop when your laptop sleeps (lid closed) as long as it was started in background mode and Power Nap / network access during sleep is enabled in macOS System Settings → Battery.

---

## Running the CLI Agent

### From a Figma URL

```bash
python3 main.py --figma-url "https://www.figma.com/design/ABC123/MyApp?node-id=8873-76498" --release-name v2.1_login
```

### From local design files

```bash
python3 main.py "Generate test cases for my_release_v1"
```

### Interactive mode

```bash
python3 main.py
# Then type: Generate test cases for my_release_v1
# Or just:   my_release_v1
```

---

## Slack Bot Commands

The bot runs on your machine and is available to your **entire Slack workspace**. Teammates just message it — no setup needed on their end.

### Trigger the bot

| Where | How |
|---|---|
| Personal DM | Type `generate test cases` (no @mention needed) |
| Any channel | `@QA-Agent generate test cases` |

### Accepted trigger phrases (spelling mistakes are OK)

```
generate test cases
create test cases
genrate testcases
creat test case
make test cases
build testcases
write test cases
```

### Conversation flow

```
1. User:  generate test cases
2. Bot:   Asks for Figma link or API key

3. User:  https://www.figma.com/design/...
4. Bot:   Asks for release name (or uses saved Figma key automatically)

5. User:  v2.1_login  (or "ok" to use suggested name)
6. Bot:   Starts generation — uploads Excel when done (~1–3 min)
```

### Figma API key memory

The bot remembers each user's Figma API key by their **Slack member ID**. After the first successful entry, the key is saved to `user_store.json` and reused automatically — no need to enter it again.

Keys are stored locally on the server machine, never sent to Slack or logged.

---

## Project Structure

```
AI-agent-Testcases-creator/
├── main.py                      # CLI entry point
├── slack_bot.py                 # Slack bot server (Socket Mode)
├── config.py                    # Env vars and constants
├── requirements.txt
├── .env.example                 # Template — copy to .env
├── .env                         # Your secrets (never commit)
├── user_store.json              # Per-user Figma API keys (auto-created)
├── CLAUDE.md                    # Claude Code agent instructions
│
├── Figma_Designs/               # Input: put your design files here
│   └── <release_name>/
│       ├── screen.json
│       ├── flow.md
│       └── notes.txt
│
├── output/                      # Output: generated Excel files
│   └── <release_name>_test_cases.xlsx
│
└── tools/
    ├── __init__.py
    ├── figma_api.py             # Figma REST API client
    ├── figma_analyzer.py        # Deep design analysis (states, flows, interactions)
    ├── figma_reader.py          # Reads local .json / .md / .txt files
    ├── testcase_generator.py    # Claude Opus 4.6 — generates test cases
    ├── excel_writer.py          # Colour-coded Excel with Summary sheet
    ├── slack_notifier.py        # Slack DM notifications
    ├── user_store.py            # Persists Figma API keys per Slack user
    └── training_examples.json  # Real-world examples used as few-shot prompts
```

---

## Design File Formats

### JSON — feature descriptor

```json
{
  "name": "Login Screen",
  "components": [
    { "type": "INPUT", "name": "Email Field" },
    { "type": "BUTTON", "name": "Login Button" }
  ],
  "flows": [
    "User enters credentials → taps Login → redirected to Home",
    "Login fails → error toast shown"
  ],
  "validations": [
    "Email must be valid format",
    "Password minimum 8 characters"
  ]
}
```

### Markdown

```markdown
# Dashboard Screen

## Components
- Header Bar: User avatar, notification bell
- Stats Cards: Orders, Revenue, Pending

## User Flows
- Tap notification bell → panel slides in
- Pull to refresh → data reloads

## Validation Rules
- Stats auto-refresh every 60 seconds
- Empty state shown when no data
```

### Plain text

Any `.txt` file with a structured description works.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **Bot not responding at all** | Check if it's running: `pgrep -fl slack_bot.py` — if nothing, start it with `nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &` |
| **Multiple bot instances running** | `pkill -f slack_bot.py` kills all, then start one fresh instance |
| **Bot stopped after laptop sleep / terminal closed** | Always start with `nohup ... &` for background mode; foreground mode (`python3 slack_bot.py`) stops when terminal closes |
| `SLACK_TOKEN not set` | Add `SLACK_TOKEN=xoxb-...` to `.env` |
| `SLACK_APP_TOKEN not set` | Add `SLACK_APP_TOKEN=xapp-...` to `.env` — needed for Socket Mode |
| Bot starts but doesn't respond in channels | Reinstall the app in Slack: OAuth & Permissions → Reinstall to Workspace |
| Bot not responding to @mentions | Verify `app_mention` is in Event Subscriptions, then reinstall app |
| `claude CLI not found` | Run `npm install -g @anthropic-ai/claude-code` and log in with `claude` |
| `No design files found` | Check `Figma_Designs/<release_name>/` exists with at least one file |
| Excel file already exists | Answer `y` to overwrite or rename the old file |
| `ConnectionResetError` | Bot auto-reconnects — wait a few seconds and it will recover |
| Check error details | `tail -50 /tmp/qaagent-bot.log` or `grep "ERROR" /tmp/qaagent-bot.log` |

---

## Notes

- Run the bot on **your machine** with your Claude Pro plan — no API charges for teammates
- Teammates need zero setup — they just message the bot in Slack
- Never commit `.env` or `user_store.json` — both contain secrets
- `user_store.json` is auto-created on first use and auto-ignored by `.gitignore`
