# QA Automation AI Agent

Generates professional QA test cases from Figma designs using **Claude Opus 4.6**. Exports colour-coded Excel sheets and sends Slack notifications.

```
Figma URL / Design Files  →  Claude Opus 4.6  →  Excel (.xlsx)  →  Slack Upload
```

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [How to Run This Bot (Read First)](#how-to-run-this-bot-read-first)
- [Bot Commands — Start / Stop / Restart / Logs](#bot-commands)
- [CLI Usage](#cli-usage)
- [Slack Bot](#slack-bot)
- [Project Structure](#project-structure)
- [Design File Formats](#design-file-formats)
- [Troubleshooting](#troubleshooting)

---

## Prerequisites

| Requirement | Check |
|---|---|
| Python 3.9+ | `python3 --version` |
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
SLACK_TOKEN=xoxb-your-bot-token
SLACK_APP_TOKEN=xapp-your-app-token
SLACK_CHANNEL=U09XXXXXXX        # your Slack Member ID

FIGMA_API_KEY=                  # optional — users can enter their own via bot
# ANTHROPIC_API_KEY=sk-ant-...  # optional — only if using paid SDK mode
```

### 3. Slack App settings

Go to [api.slack.com/apps](https://api.slack.com/apps) → your app:

**OAuth & Permissions → Bot Token Scopes:**
```
chat:write  files:write  im:history  im:read
channels:history  groups:history  app_mentions:read
```

**Event Subscriptions → Bot events:**
```
app_mention  message.im  message.channels  message.groups
```

**Settings → Socket Mode:** Enable and generate an App-Level Token with `connections:write`.

After any change → **OAuth & Permissions → Reinstall to Workspace**

---

## How to Run This Bot (Read First)

This bot runs as a macOS **LaunchAgent** — a system-managed background service that:
- starts automatically when you log in
- restarts automatically if it crashes (after 5 seconds)
- always logs to `/tmp/qaagent-bot.log`

### DO NOT use these commands to manage the bot

```bash
# WRONG — creates extra instances on top of the LaunchAgent-managed one
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
python3 slack_bot.py

# WRONG — LaunchAgent will immediately respawn the process after pkill kills it
pkill -f slack_bot.py
pkill -9 -f slack_bot.py
```

Using the above commands while the LaunchAgent is active causes **multiple instances** to run simultaneously. They all write to the same log file (garbled output) and each handles different messages with split state — the bot becomes unreliable.

### Always use launchctl

```bash
# Start
launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist

# Stop
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist

# Restart
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist && sleep 1 && launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist

# Live logs
tail -f /tmp/qaagent-bot.log
```

### If you ask an AI assistant (e.g. Claude Code) to manage this bot

Tell it explicitly:

> "This bot is managed by a LaunchAgent. Use `launchctl load/unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist` to start/stop it. Never use `nohup python3 slack_bot.py` or `pkill` directly."

---

## Bot Commands

> **The bot is managed by a macOS LaunchAgent. Always use `launchctl` — never `nohup` or `pkill` directly.**

Logs are always at `/tmp/qaagent-bot.log`.

---

### Quick Reference

| Task | Command |
|---|---|
| **Start** | `launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist` |
| **Stop** | `launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist` |
| **Restart** | `launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist && sleep 1 && launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist` |
| **Check if running** | `pgrep -fl slack_bot.py` |
| **Live logs** | `tail -f /tmp/qaagent-bot.log` |
| **Last 50 lines** | `tail -50 /tmp/qaagent-bot.log` |
| **Errors only** | `grep "ERROR\|WARNING" /tmp/qaagent-bot.log` |

---

### Start the Bot

```bash
launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist
```

Verify it started (you should see exactly one line):

```bash
pgrep -fl slack_bot.py
```

Stream the log to confirm it connected:

```bash
tail -f /tmp/qaagent-bot.log
```

Expected startup output:
```
INFO  Bot user ID: U0AKHFPTE1J  (qaagent)
INFO  ⚡️ Bolt app is running!
INFO  A new session has been established
```

The LaunchAgent also starts the bot automatically when you log in — no manual start needed after a reboot.

---

### Stop the Bot

```bash
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist
```

Verify it stopped:

```bash
pgrep -fl slack_bot.py || echo "Bot stopped"
```

---

### Restart the Bot

```bash
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist
sleep 1
launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist
tail -f /tmp/qaagent-bot.log
```

---

### Clear Logs and Restart Fresh

```bash
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist
> /tmp/qaagent-bot.log
launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist
tail -f /tmp/qaagent-bot.log
```

---

### Fix Multiple Instances Running

If `pgrep -fl slack_bot.py` shows more than one line, extra instances were started manually.
Unload the LaunchAgent first (to prevent it from respawning), kill everything, then reload:

```bash
launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist
pkill -9 -f slack_bot.py
sleep 1
pgrep -fl slack_bot.py || echo "All stopped"
launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist
tail -f /tmp/qaagent-bot.log
```

---

### Live Logs

Stream logs in real time (press `Ctrl+C` to stop):

```bash
tail -f /tmp/qaagent-bot.log
```

Last 50 lines:

```bash
tail -50 /tmp/qaagent-bot.log
```

Errors and warnings only:

```bash
grep "ERROR\|WARNING" /tmp/qaagent-bot.log
```

Pipeline activity (test case generation events):

```bash
grep "PIPELINE" /tmp/qaagent-bot.log
```

File uploads:

```bash
grep -i "upload" /tmp/qaagent-bot.log
```

---

### Why Did the Bot Stop?

| Cause | Fix |
|---|---|
| Python error / crash | LaunchAgent auto-restarts it after 5 s — check `tail -50 /tmp/qaagent-bot.log` for the error |
| Slack connection dropped | Bot auto-reconnects; if it hangs, restart via launchctl |
| You ran `launchctl unload` | Run `launchctl load` again |
| Mac just booted | Bot starts automatically on login via the LaunchAgent — no manual action needed |

---

## CLI Usage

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
# Prompted: enter a release name or trigger phrase
```

---

## Slack Bot

The bot runs on your machine and is available to your **entire Slack workspace**. Teammates just message it — no setup needed on their end.

### How to trigger

| Where | How |
|---|---|
| DM the bot | `generate test cases` |
| Any channel | `@QA-Agent generate test cases` |

Common trigger phrases (typos are OK):
```
generate test cases / create test cases / make test cases
genrate testcases / creat test case / build testcases
```

### Conversation flow

```
User  →  "generate test cases"
Bot   →  Asks for Figma link / API key
User  →  https://www.figma.com/design/...
Bot   →  Asks for release name
User  →  "v2.1_login"
Bot   →  Generating... uploads Excel when done (~1–3 min)
```

### Figma API key memory

The bot saves each user's Figma API key by Slack member ID to `user_store.json`. After the first successful entry, it's reused automatically. Keys are never sent to Slack or logged.

---

## Project Structure

```
AI-agent-Testcases-creator/
├── main.py                      # CLI entry point
├── slack_bot.py                 # Slack bot (Socket Mode)
├── config.py                    # Env vars and constants
├── requirements.txt
├── .env.example                 # Copy to .env and fill in secrets
├── .env                         # Your secrets — never commit
├── user_store.json              # Per-user Figma API keys (auto-created)
│
├── Figma_Designs/               # Input: design files go here
│   └── <release_name>/
│       ├── screen.json
│       ├── flow.md
│       └── notes.txt
│
├── output/                      # Output: generated Excel files
│   └── <release_name>_test_cases.xlsx
│
└── tools/
    ├── figma_api.py             # Figma REST API client
    ├── figma_analyzer.py        # Design analysis (states, flows, interactions)
    ├── figma_reader.py          # Reads local .json / .md / .txt files
    ├── testcase_generator.py    # Claude Opus 4.6 — generates test cases
    ├── excel_writer.py          # Colour-coded Excel with Summary sheet
    ├── slack_notifier.py        # Slack DM notifications
    ├── user_store.py            # Persists Figma API keys per Slack user
    └── training_examples.json  # Few-shot examples for the LLM prompt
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
| Bot not responding | `pgrep -fl slack_bot.py` — if nothing, `launchctl load ~/Library/LaunchAgents/com.qaagent.slackbot.plist` |
| Multiple instances running | Unload LaunchAgent first, then `pkill -9 -f slack_bot.py`, then reload — see "Fix Multiple Instances" section |
| Bot keeps respawning after `pkill` | That's the LaunchAgent auto-restarting it — use `launchctl unload` to actually stop it |
| `SLACK_TOKEN not set` | Add `SLACK_TOKEN=xoxb-...` to `.env` |
| `SLACK_APP_TOKEN not set` | Add `SLACK_APP_TOKEN=xapp-...` to `.env` |
| Bot starts but ignores channel messages | Reinstall the app: OAuth & Permissions → Reinstall to Workspace |
| Bot not responding to @mentions | Confirm `app_mention` is in Event Subscriptions, then reinstall |
| No design files found | Check `Figma_Designs/<release_name>/` has at least one file |
| Excel file already exists | Answer `y` to overwrite or rename the old file |
| `ConnectionResetError` | Bot auto-reconnects; if it hangs, restart it |
| Check errors | `tail -50 /tmp/qaagent-bot.log` or `grep "ERROR" /tmp/qaagent-bot.log` |

---

## Notes

- Run the bot on **your machine** with your Claude Pro plan — no API charges for teammates
- Teammates need zero setup — they just message the bot in Slack
- Never commit `.env` or `user_store.json` — both contain secrets
