# QA Agent — User Guide

The QA Agent automatically generates test cases from your UI designs and sends them as a colour-coded Excel file via Slack.

---

## For Teammates (No Setup Needed)

### 1. Start the bot

DM `@QA-Agent` in Slack or mention it in any channel:

```
generate test cases
```

Variations like `create test cases`, `make test cases`, or typos all work.

---

### 2. Choose how to share your design

The bot will ask how you want to provide the design:

```
1️⃣  Figma Link       → paste a Figma URL
2️⃣  Figma API Key    → browse your team's projects
3️⃣  Upload Screenshots → no Figma access needed
```

---

### Option 1 — Figma Link

1. Paste a Figma URL (e.g. `https://www.figma.com/design/ABC123/My-App`)
2. Pick a page when prompted
3. Enter a release name (e.g. `v2.1_login`)
4. Wait 1–3 minutes — the bot uploads the Excel file when done

**First time only:** The bot will ask for your Figma API token via a secure button. To get one:
- Go to figma.com → Profile → Settings → Personal Access Tokens → Generate new token
- Your token is saved on the server — you won't need to enter it again

---

### Option 2 — Upload Screenshots

No Figma access? Just take screenshots of your designs and upload them to Slack.

1. Upload screenshots one by one (any order, any design tool)
2. Type `done` when finished
3. Enter a release name
4. Wait 1–3 minutes — the bot uploads the Excel file

**Tips for better results:**
- Include every screen state: empty, filled, error, success
- Full-screen screenshots work better than partial crops
- No limit on the number of screenshots

---

### Option 3 — Browse Figma Projects

1. Paste your Figma team page URL
2. Pick a project, then pick a file
3. The bot generates and uploads automatically

---

### What you get

An `.xlsx` file with:

| Sheet | Contents |
|---|---|
| Summary | Totals by type and priority |
| All Test Cases | Every test case, colour-coded |
| Per-feature sheets | One sheet per screen |

**Each test case includes:** Title, Precondition, Steps, Expected Result, Type, Priority

**Colour coding:** Red = High priority · Yellow = Medium · White = Low

---

### Good to know

- **Queue:** If a teammate is generating at the same time, you'll be queued automatically — just wait.
- **Cooldown:** 90 seconds between runs per user.
- **Figma rate limit:** If you see an IP-blocked message, wait 1–2 hours and use the screenshot method instead.

---

## For Admins — Setup

### Requirements

- Python 3.9+
- Slack Bot Token (`xoxb-...`) and App Token (`xapp-...`) from [api.slack.com/apps](https://api.slack.com/apps)
- Claude Code CLI: `npm install -g @anthropic-ai/claude-code` then run `claude` to log in

### Install

```bash
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```env
SLACK_TOKEN=xoxb-your-bot-token
SLACK_APP_TOKEN=xapp-your-app-token
SLACK_CHANNEL=U09XXXXXXX       # your Slack Member ID
FIGMA_API_KEY=                 # optional — users can enter their own
# ANTHROPIC_API_KEY=           # leave blank to use Claude Pro CLI (no API charges)
```

### Slack App Permissions

At [api.slack.com/apps](https://api.slack.com/apps) → your app:

**Bot Token Scopes:** `chat:write`, `files:write`, `files:read`, `im:history`, `im:read`, `channels:history`, `groups:history`, `app_mentions:read`

**Event Subscriptions:** `app_mention`, `message.im`, `message.channels`, `message.groups`

**Settings → Socket Mode:** Enable and generate an App-Level Token with `connections:write`

After any change → **Reinstall to Workspace**

### Bot Management

| Task | Command |
|---|---|
| Start (background) | `nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 & echo "PID: $!"` |
| Check status | `pgrep -fl slack_bot.py` |
| Stop | `pkill -f slack_bot.py` |
| Restart | `pkill -f slack_bot.py && sleep 1 && nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &` |
| Live logs | `tail -f /tmp/qaagent-bot.log` |
| Errors only | `grep "ERROR" /tmp/qaagent-bot.log` |

> The bot runs on your Mac using your Claude Pro plan — no API charges for teammates.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Bot not responding | Check it's running: `pgrep -fl slack_bot.py`. If empty, start it. |
| Multiple instances | `pkill -f slack_bot.py`, then start once |
| Stopped after sleep/terminal close | Always use background mode (`nohup ... &`) |
| Figma IP blocked | Wait 1–2 hours; use screenshot method in the meantime |
| Screenshots not detected | Upload images only after saying "generate test cases" |
| Bot doesn't respond to @mentions | Add `app_mention` to Event Subscriptions and reinstall the Slack app |
| `SLACK_TOKEN not set` | Add `SLACK_TOKEN=xoxb-...` to `.env` |
| `claude CLI not found` | Run `npm install -g @anthropic-ai/claude-code` and log in |
| Check logs | `tail -50 /tmp/qaagent-bot.log` |

---

> Never commit `.env` or `user_store.json` — both contain secrets.
