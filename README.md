# QA Automation AI Agent

Automatically generates professional QA test cases from Figma design files using **Claude Opus 4.6**. Exports colour-coded Excel sheets and sends a Slack DM when done.

---

## How It Works

```
Figma_Designs/<release>/   →   Claude Opus 4.6   →   output/<release>_test_cases.xlsx   →   Slack DM
```

1. Reads design files (`.json`, `.md`, `.txt`) from `Figma_Designs/<release_name>/`
2. Generates 20–50 test cases per feature (Positive, Negative, Edge Case, Validation, UI Behavior, Navigation, Boundary)
3. Exports a colour-coded Excel file with a Summary sheet + one sheet per feature
4. Sends a Slack DM with the results summary

---

## Prerequisites

| Requirement | Version / Notes |
|---|---|
| Python | 3.9 or higher |
| Claude Code CLI | `claude` must be in PATH |
| Anthropic API Key | Claude Opus 4.6 access required |
| Slack Bot Token | Optional — for DM notifications |

### Install Claude Code CLI

```bash
npm install -g @anthropic-ai/claude-code
```

---

## Setup

### 1. Clone / download the project

```bash
cd /Users/pradipware/Documents/Ai\ Agents/AI-agent-Testcases-creator
```

### 2. Install Python dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in your values:

```env
# Required
ANTHROPIC_API_KEY=sk-ant-...

# Slack — Option A: Bot Token (sends a DM to you)
SLACK_TOKEN=xoxb-your-bot-token
SLACK_CHANNEL=U09XXXXXXX      # your Slack Member ID

# Slack — Option B: Incoming Webhook (sends to a channel)
# SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
```

**How to get your Slack Member ID:** In Slack, click your profile picture → View Profile → ⋮ (More) → Copy member ID

**How to create a Slack Bot Token:**
1. Go to https://api.slack.com/apps → Create New App → From Scratch
2. OAuth & Permissions → Bot Token Scopes → add `chat:write`
3. Install App to Workspace → copy the **Bot User OAuth Token** (`xoxb-...`)

---

## Add Your Design Files

Create a folder inside `Figma_Designs/` named after your release:

```
Figma_Designs/
  my_release_v1/
    login_screen.json
    dashboard.md
    settings.txt
```

### Supported File Formats

**JSON** — Figma export or feature descriptor:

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

**Markdown** — Any structured `.md` file. Use headings (`##`) for sections:

```markdown
# Dashboard Screen

## Components
- Header Bar: User avatar, notification bell
- Stats Cards: Orders, Revenue, Pending

## User Flows
- Tap notification bell → panel slides in
- Pull to refresh → data reloaded

## Validation Rules
- Stats auto-refresh every 60 seconds
- Empty state shown when no data
```

**Plain text** — `.txt` files with any structured description.

---

## Running the Agent

### Option A — Command line argument

```bash
python3 main.py "Generate test cases for my_release_v1"
```

### Option B — Interactive mode

```bash
python3 main.py
```

Then type your command at the prompt:

```
> Generate test cases for my_release_v1
```

Or just the release name:

```
> my_release_v1
```

### Option C — Claude Code slash command (inside Claude Code CLI)

```
/generate-testcases
```

### Option D — Trigger phrase (inside Claude Code)

Say:

```
Generate test cases for my_release_v1
```

Claude Code will run `python3 main.py "Generate test cases for my_release_v1"` automatically.

---

## Output

Generated files are saved to `output/`:

```
output/
  my_release_v1_test_cases.xlsx
```

The Excel file contains:
- **All Test Cases** sheet — every test case in one view
- **Per-feature sheets** — one sheet per design file
- **Summary** sheet — counts by type and priority

Each test case has these columns:

| Column | Description |
|---|---|
| Title | Short name of the test case |
| Precondition | State required before running the test |
| Steps | Numbered step-by-step actions |
| Expected Result | What should happen |
| Type | Positive / Negative / Edge Case / Validation / UI Behavior / Navigation / Boundary |
| Priority | High / Medium / Low |

---

## Project Structure

```
AI-agent-Testcases-creator/
├── main.py                    # CLI entry point / orchestrator
├── config.py                  # Environment variables and constants
├── requirements.txt           # Python dependencies
├── .env.example               # Environment variable template
├── .env                       # Your actual secrets (never commit this)
├── CLAUDE.md                  # Claude Code agent instructions
├── Figma_Designs/             # Put your design files here
│   └── sample_release/        # Example release folder
│       ├── login_screen.json
│       └── dashboard.md
├── output/                    # Generated Excel files
└── tools/
    ├── __init__.py
    ├── figma_reader.py        # Parses .json / .md / .txt design files
    ├── testcase_generator.py  # Calls Claude Opus 4.6 with streaming
    ├── excel_writer.py        # Builds colour-coded Excel workbook
    └── slack_notifier.py      # Sends Slack DM or webhook notification
```

---

## Example Run

```bash
$ python3 main.py "Generate test cases for sample_release"

  ██████   █████       ████████ ...
  QA Automation AI Agent

─────────────────── Release: sample_release ───────────────────

Step 1/5 — Reading Figma designs ...
  Found 2 feature(s)

Step 2/5 — Generating test cases with Claude Opus 4.6 ...
  Total: 74 test case(s) generated

Step 3/5 — Exporting to Excel ...

✅ Generation Complete
┌─────────────────────────────────────────────────────┐
│  Release:               sample_release              │
│  Features Processed:    2                           │
│  Test Cases Generated:  74                          │
│  Excel File:            output/sample_release_...   │
│  Time Elapsed:          42.3s                       │
└─────────────────────────────────────────────────────┘

Step 4/5 — Sending Slack notification ...
Step 5/5 — Done! ✓
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `Claude Code CLI not found` | Run `npm install -g @anthropic-ai/claude-code` and ensure `claude` is in your PATH |
| `No design files found` | Check that your release folder exists inside `Figma_Designs/` with at least one `.json`, `.md`, or `.txt` file |
| `ANTHROPIC_API_KEY not set` | Add your key to `.env` |
| Slack notification skipped | If `SLACK_TOKEN` or `SLACK_WEBHOOK_URL` is not set, Slack is silently skipped — this is expected |
| Excel file exists prompt | Answer `y` to overwrite, or rename/delete the existing file first |

---

## Notes

- Never commit your `.env` file — it contains secrets
- Never modify files inside `Figma_Designs/` subfolders (the agent reads them as-is)
- Generation time depends on the number of features and Claude API response time (typically 30–90 seconds)


# Always run this bot in the terminal 
Install as background service (so it always runs)

  bash setup_bot.sh