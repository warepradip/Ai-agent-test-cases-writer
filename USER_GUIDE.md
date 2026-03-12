# QA Automation AI Agent

Automatically generates professional QA test cases from your UI designs using **Claude Opus 4.6**. Works with Figma links, Figma API browsing, or plain screenshots — no Figma token required for the screenshot option. Exports colour-coded Excel sheets directly to Slack.

```
Figma URL  ─┐
Figma API  ─┼─→  Claude Opus 4.6  →  Excel (.xlsx)  →  Slack Upload
Screenshots ─┘
```

> **Teammates need zero setup.** The bot runs on one machine and is available to everyone in your Slack workspace. Just DM it or @mention it in a channel.

---

## Table of Contents

- [For Teammates — How to Use the Bot](#for-teammates--how-to-use-the-bot)
  - [Step 1 — Trigger the bot](#step-1--trigger-the-bot)
  - [Method A — Figma Link](#method-a--figma-link-easiest-with-token)
  - [Method B — Upload Screenshots](#method-b--upload-screenshots-no-token-needed)
  - [Method C — Browse Figma Projects](#method-c--browse-figma-projects)
  - [Understanding the Excel output](#understanding-the-excel-output)
  - [Tips and tricks](#tips-and-tricks)
- [For Admins — Server Setup](#for-admins--server-setup)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Environment configuration](#environment-configuration)
  - [Slack App configuration](#slack-app-configuration)
  - [Bot Management](#bot-management)
- [Troubleshooting](#troubleshooting)

---

## For Teammates — How to Use the Bot

### Step 1 — Trigger the bot

| Where | What to type |
|---|---|
| DM the bot directly | `generate test cases` |
| In any channel | `@QA-Agent generate test cases` |

Spelling mistakes are fine — the bot understands fuzzy triggers:

```
generate test cases  ✓
create test cases    ✓
genrate testcases    ✓
make test cases      ✓
write test cases     ✓
```

Once triggered, the bot will ask how you want to provide your design. You have **3 options**:

```
👋 QA Test Case Generator

1️⃣  Figma Design Link        → paste a Figma URL
2️⃣  Figma API Key            → browse your projects
3️⃣  Upload Screenshots       → no token needed!
```

---

### Method A — Figma Link *(easiest, with token)*

**Full conversation flow:**

```
You:   generate test cases
Bot:   Shows the 3 options above

You:   https://www.figma.com/design/ABC123/My-App?node-id=8873-76498
Bot:   ✅ Figma file detected! Fetching pages...
Bot:   Which page? 1. Landing Page  2. Login  3. Dashboard

You:   2
Bot:   What release name? (or "ok" to use suggested)

You:   v2.1_login
Bot:   🚀 Generating... (1–3 min)
Bot:   ✅ Done! Uploads Excel file
```

**First time only** — the bot needs your Figma API key to fetch the design. It will show a secure button:

```
Bot:   🔑 Enter Token Securely  [button]
```

Click the button → a private dialog opens → paste your token → submit.
The key is saved against your Slack account — you never need to enter it again.

**How to get your Figma API key:**
1. Open [figma.com](https://figma.com) → click your profile picture → **Settings**
2. Scroll to **Personal Access Tokens** → click **Generate new token**
3. Name it anything (e.g. `QA Agent`) → copy the `figd_...` token
4. Paste it in the secure dialog when the bot asks

> Your token is saved only on the server machine, never logged or sent to Slack.

---

### Method B — Upload Screenshots *(no token needed)*

No Figma access? No token? No problem. Take screenshots of your design screens and upload them directly to Slack.

**Full conversation flow:**

```
You:   generate test cases
Bot:   Shows the 3 options

You:   [upload Screenshot 1 — e.g. Home screen]
Bot:   📸 Screenshot 1 received! Send the next screenshot or type "done"

You:   [upload Screenshot 2 — e.g. Login screen]
Bot:   📸 Screenshot 2 received! Send the next screenshot or type "done"

You:   [upload Screenshot 3 — e.g. Dashboard]
Bot:   📸 Screenshot 3 received! Send the next screenshot or type "done"

You:   done
Bot:   What release name? (e.g. v2.1_login or just "ok")

You:   v2.1_login
Bot:   🖼️ Analysing 3 screenshot(s)... (1–3 min)
Bot:   ✅ Done! Uploads Excel file
```

**Tips for best results:**

- Upload screenshots **in order** — screen 1, screen 2, screen 3 — so the bot understands the user flow
- Take full-screen screenshots (not partial crops) so all elements are visible
- Include every state you want tested: empty state, filled form, error state, success state
- Works with any design tool — Figma, Sketch, Adobe XD, Zeplin, web screenshots
- **No limit** on the number of screenshots — send as many as you need

**How to take screenshots from Figma:**
- Select a frame in Figma → right-click → **Copy/Paste as** → **Copy as PNG**
- Or: File → Export → export each frame as PNG
- Or: simply screenshot your browser with the design open (Cmd+Shift+4 on Mac)

---

### Method C — Browse Figma Projects

If you want to pick a file from your team's Figma workspace:

```
You:   generate test cases
Bot:   Shows the 3 options

You:   [Enter Figma API key via secure button — first time only]
Bot:   ✅ Token verified! How would you like to pick a design?
       Option A — Direct file link (paste Figma URL)
       Option B — Browse team projects (paste team page URL)

You:   https://www.figma.com/files/team/987654321/My-Team
Bot:   🔍 Fetching projects...
Bot:   1. Mobile App   2. Web Platform   3. Design System

You:   2
Bot:   1. Login Flow   2. Dashboard   3. Onboarding

You:   1
Bot:   🚀 Generating... uploads Excel when done
```

---

### Understanding the Excel output

The bot uploads an `.xlsx` file with:

| Sheet | What's in it |
|---|---|
| **Summary** | Total test cases, counts by type and priority |
| **All Test Cases** | Every test case in one sheet, colour-coded by priority |
| **Per-feature sheets** | One sheet per screen / feature |

**Each test case has:**

| Column | Description |
|---|---|
| Title | Clear, action-oriented test name |
| Precondition | System state required before the test |
| Steps | Numbered step-by-step instructions |
| Expected Result | What should happen |
| Type | Positive / Negative / Edge Case / Validation / UI / Navigation |
| Priority | High / Medium / Low |

**Colour coding:**
- 🔴 Red highlight = High priority
- 🟡 Yellow highlight = Medium priority
- ⚪ No highlight = Low priority

---

### Tips and tricks

**Queue — if another teammate is generating at the same time:**
```
Bot:   ⏳ You're in the queue — position 2.
       1 generation ahead of you. I'll start yours automatically.
```
Just wait — the bot will start your generation automatically and message you when it's ready.

**Cooldown — wait 90 seconds between runs:**
To protect the shared Figma connection for everyone, there is a 90-second cooldown per user between generations.

**Figma rate limits:**
If you see a message like *"Figma rate limit hit — your IP is temporarily blocked"*, the bot's server IP has been temporarily blocked by Figma. This affects all users. Wait 1–2 hours and try again. Creating a new Figma token will NOT help (it's IP-based, not token-based).

**Re-using your Figma token:**
Once you enter your Figma token, the bot remembers it forever. You never need to enter it again unless you delete it from Figma or it expires.

---

## For Admins — Server Setup

### Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.9+ | `python3 --version` |
| Claude Code CLI | `npm install -g @anthropic-ai/claude-code` then `claude` to log in |
| Slack Bot Token | `xoxb-...` from api.slack.com/apps |
| Slack App Token | `xapp-...` — required for Socket Mode |
| Figma API Key | Optional — users can provide their own |

---

### Installation

```bash
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
pip install -r requirements.txt
```

---

### Environment configuration

```bash
cp .env.example .env
```

Edit `.env`:

```env
# Slack (required)
SLACK_TOKEN=xoxb-your-bot-token
SLACK_APP_TOKEN=xapp-your-app-token
SLACK_CHANNEL=U09XXXXXXX        # your Slack Member ID (for notifications)

# Figma (optional — users can enter their own key via the bot)
FIGMA_API_KEY=

# Anthropic SDK (optional — leave blank to use Claude Pro CLI, no API charges)
# ANTHROPIC_API_KEY=sk-ant-...
```

---

### Slack App configuration

Go to [api.slack.com/apps](https://api.slack.com/apps) → your app:

**OAuth & Permissions → Bot Token Scopes:**
```
chat:write
files:write
files:read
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

**Settings → Socket Mode:** Enable → generate App-Level Token with `connections:write`

After any scope/event change → **OAuth & Permissions → Reinstall to Workspace**

---

### Bot Management

> All commands run from the project directory:
> ```bash
> cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
> ```

#### Quick Reference

| Task | Command |
|---|---|
| Start (background, recommended) | `nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 & echo "PID: $!"` |
| Start (foreground) | `python3 slack_bot.py` |
| Check if running | `pgrep -fl slack_bot.py` |
| Stop | `pkill -f slack_bot.py` |
| Restart | `pkill -f slack_bot.py && sleep 1 && nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 & echo "PID: $!"` |
| Live logs | `tail -f /tmp/qaagent-bot.log` |
| Last 50 lines | `tail -50 /tmp/qaagent-bot.log` |
| Filter errors | `grep "ERROR\|WARNING" /tmp/qaagent-bot.log` |
| Filter pipeline | `grep "PIPELINE\|IMAGE_PIPELINE" /tmp/qaagent-bot.log` |
| Kill all duplicates | `pkill -f slack_bot.py` then start once |

#### Start the bot

**Background mode** (recommended — survives terminal close):

```bash
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
echo "Bot PID: $!"
```

**Foreground mode** (for debugging — stops when terminal closes):

```bash
python3 slack_bot.py
```

#### Check if running

```bash
pgrep -fl slack_bot.py
```

Running → shows a line like `92345 /usr/bin/python3 slack_bot.py`
Not running → no output
Multiple instances → multiple lines (kill all and start fresh)

#### Stop / restart

```bash
# Stop
pkill -f slack_bot.py

# Restart
pkill -f slack_bot.py && sleep 1 && nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &
```

#### Log filtering

```bash
tail -f /tmp/qaagent-bot.log                        # live stream
grep "ERROR\|WARNING" /tmp/qaagent-bot.log          # errors only
grep "PIPELINE" /tmp/qaagent-bot.log                # Figma pipeline events
grep "IMAGE_PIPELINE" /tmp/qaagent-bot.log          # screenshot pipeline events
grep "U09GDSTA9QA" /tmp/qaagent-bot.log             # filter by Slack user ID
grep "UPLOAD" /tmp/qaagent-bot.log                  # file upload events
```

#### Sample log output

```
18:34:06  INFO   Bot user ID: U0AKHFPTE1J  (qaagent)
18:34:07  INFO   ⚡️ Bolt app is running!
18:58:41  INFO   EVENT  type=message  user=U09GDSTA9QA  text='generate test cases'
18:58:50  INFO   IMAGE_UPLOAD  user=U09GDSTA9QA  files=3  state=WAITING_FIGMA_SOURCE
18:58:51  INFO   IMAGE_PIPELINE START  user=U09GDSTA9QA  release=v2.1_login  images=3
19:01:10  INFO   IMAGE_PIPELINE END  user=U09GDSTA9QA  test_cases=42
19:01:12  INFO   IMAGE_PIPELINE UPLOAD SUCCESS  file=v2.1_login_test_cases.xlsx
```

#### Why did the bot stop?

| Cause | Fix |
|---|---|
| Terminal window closed | Use background mode (`nohup ... &`) |
| Mac restarted | Start the bot again after boot |
| Python error / crash | Check logs: `tail -50 /tmp/qaagent-bot.log`, fix, restart |
| Slack connection dropped | Bot auto-reconnects; if it doesn't, restart |

> The bot does NOT stop when your laptop sleeps as long as it was started in background mode and Power Nap is enabled in macOS System Settings → Battery.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| **Bot not responding at all** | `pgrep -fl slack_bot.py` — if empty, start it: `nohup python3 slack_bot.py > /tmp/qaagent-bot.log 2>&1 &` |
| **Multiple bot instances running** | `pkill -f slack_bot.py` kills all, then start one fresh instance |
| **Bot stopped after sleep / terminal close** | Always start with `nohup ... &`; foreground mode stops when terminal closes |
| **"Figma rate limit hit — IP blocked"** | Wait 1–2 hours; a new Figma token will NOT help (IP-based limit). Use screenshot method instead |
| **Figma pages stuck on "Fetching..."** | Large file timeout — try again in a moment, or use a specific frame URL (`?node-id=...`) |
| **Screenshots not being picked up** | Make sure you upload images while in an active session (after saying "generate test cases") |
| **Test cases don't match my design** | Upload more screenshots covering all screens; make sure screenshots are full-screen and clear |
| **Queue message shown** | A teammate is generating — wait, you'll be started automatically |
| `SLACK_TOKEN not set` | Add `SLACK_TOKEN=xoxb-...` to `.env` |
| `SLACK_APP_TOKEN not set` | Add `SLACK_APP_TOKEN=xapp-...` to `.env` |
| Bot starts but doesn't respond in channels | Reinstall the Slack app: OAuth & Permissions → Reinstall to Workspace |
| Bot not responding to @mentions | Verify `app_mention` is in Event Subscriptions, then reinstall |
| `claude CLI not found` | Run `npm install -g @anthropic-ai/claude-code` and log in with `claude` |
| Excel file already exists | Answer `y` to overwrite, or rename the old file |
| Check error details | `tail -50 /tmp/qaagent-bot.log` or `grep "ERROR" /tmp/qaagent-bot.log` |

---

## Notes

- The bot runs on **one machine** (your Mac) with your Claude Pro plan — no API charges for teammates
- Teammates need **zero setup** — they just message the bot in Slack
- Figma tokens are stored locally on the server machine, never in Slack or any external service
- Never commit `.env` or `user_store.json` — both contain secrets
- `user_store.json` is auto-created on first use and auto-ignored by `.gitignore`
