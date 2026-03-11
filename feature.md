# QA Automation AI Agent — Analysis & Feature Roadmap

> Generated: 2026-03-11
> Analyzed by: Claude Code (claude-sonnet-4-6)

---

## 1. Current State (What Works Well)

| Area | Status |
|---|---|
| Modular tool architecture (`tools/`) | ✅ Clean separation of concerns |
| Multi-user Slack bot with per-user sessions | ✅ Solid foundation |
| Local design file parsing (JSON, MD, TXT) | ✅ Works correctly |
| FigmaAnalyzer — states, interactions, prototype links | ✅ New, working |
| Excel export with colour-coded sheets | ✅ Good quality output |
| Test case type coverage (7 types) | ✅ Comprehensive prompt |
| Graceful Slack fallback (webhook → bot token) | ✅ Resilient |

---

## 2. Critical Issues (Fix First)

### 2.1 Race Condition in Slack Bot Sessions — `slack_bot.py`
**Problem:** The global `sessions` dict is read and written from multiple Slack event handler threads simultaneously with no locking. Two users messaging at the exact same time can corrupt each other's session state.

**Fix:**
```python
import threading
_sessions_lock = threading.Lock()

def _get_session(user, channel):
    with _sessions_lock:
        return sessions.get(f"{user}:{channel}", {}).copy()

def _set_session(user, channel, data):
    with _sessions_lock:
        sessions[f"{user}:{channel}"] = data
```

---

### 2.2 API Key Sent in Plain Slack Message — `slack_bot.py`
**Problem:** The bot asks users to paste their Figma Personal Access Token directly in a Slack message (line ~248). Slack messages are searchable, logged, and visible to workspace admins. If the workspace is compromised, all keys are exposed.

**Fix options (pick one):**
- Use a Slack modal (pop-up dialog) with `views.open` — input is never stored in message history
- Use Figma OAuth 2.0 so users authorise via browser, no token is ever sent to Slack
- Add a warning message telling users to DM the bot privately, not in a public channel

---

### 2.3 `--dangerously-skip-permissions` Flag — `testcase_generator.py`
**Problem:** `subprocess.run(["claude", "-p", ..., "--dangerously-skip-permissions"])` bypasses Claude Code safety guards. This is explicitly unsupported, can break silently in future Claude CLI versions, and is a security risk in multi-user environments.

**Fix:** Replace the subprocess call with the official Anthropic Python SDK:
```python
import anthropic

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
response = client.messages.create(
    model="claude-opus-4-6",
    max_tokens=16000,
    thinking={"type": "enabled", "budget_tokens": 8000},
    messages=[{"role": "user", "content": prompt}]
)
```
This also unlocks streaming, adaptive thinking, and proper error codes.

---

### 2.4 Path Traversal Vulnerability — `main.py`, `figma_reader.py`
**Problem:** Release names from user input are used directly in file paths without sanitization.
`FigmaReader("../../etc/passwd")` would attempt to read outside the project directory.

**Fix:** Add a sanitizer in `config.py`:
```python
import re

def sanitize_release_name(name: str) -> str:
    # Remove path separators and control chars, collapse spaces
    name = re.sub(r"[^\w\s\-.]", "", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name[:80] or "release"
```
Apply before any path construction in `main.py` and `FigmaReader.__init__`.

---

### 2.5 Figma API Pagination Missing — `figma_api.py`
**Problem:** `get_team_projects()` and `get_project_files()` return only the first page of results. Figma paginates responses. Teams with >100 projects or files silently show incomplete lists.

**Fix:** Loop using Figma's cursor-based pagination:
```python
def get_project_files(self, project_id: str) -> List[Dict]:
    files, cursor = [], None
    while True:
        params = {"cursor": cursor} if cursor else {}
        resp = self._get(f"/projects/{project_id}/files", params=params)
        files.extend(resp.get("files", []))
        cursor = resp.get("cursor")
        if not cursor:
            break
    return files
```

---

## 3. High Priority Improvements

### 3.1 Switch to Anthropic SDK (replaces `claude -p` subprocess)
**Current:** `subprocess.run(["claude", "-p", ...])` — fragile, requires Claude CLI installed on the server, uses `--dangerously-skip-permissions`.

**Benefit:** Works on any machine with just `pip install anthropic`. Supports streaming, adaptive thinking, proper error handling, retries, and model selection. No CLI needed.

**Impact:** `testcase_generator.py` full rewrite of `_call_claude_cli()`. Add `ANTHROPIC_API_KEY` to `.env`.

---

### 3.2 Thread-Safe Session Persistence for Slack Bot
**Current:** Sessions are in-memory only. Bot restart loses all in-progress conversations.

**Fix:** Persist sessions to a file or lightweight store:
```python
# Simple: shelve (built-in, no dependencies)
import shelve
with shelve.open("sessions.db") as db:
    db[key] = session_data
```
Or use Redis for multi-process deployments.

---

### 3.3 Retry Logic with Exponential Backoff
**Current:** All Figma API calls are single-shot. One network hiccup fails the whole pipeline.

**Fix:** Add a retry decorator:
```python
import time

def with_retry(fn, retries=3, backoff=2.0):
    for attempt in range(retries):
        try:
            return fn()
        except Exception as exc:
            if attempt == retries - 1:
                raise
            time.sleep(backoff ** attempt)
```

---

### 3.4 Excel Sheet Name Sanitization — `excel_writer.py`
**Current:** Only strips `/` and `\` from sheet names. Characters like `:`, `?`, `*`, `[`, `]` still cause silent Excel corruption.

**Fix:**
```python
def _safe_sheet_name(self, name: str) -> str:
    invalid = r'[\\/*?:\[\]]'
    clean = re.sub(invalid, "", name)[:31]
    return clean or "Sheet"
```

---

### 3.5 Input Validation on Test Case Fields — `testcase_generator.py`
**Current:** Any dict Claude returns is accepted, even if `title` is empty or `steps` is "N/A".

**Fix:** Add a validator:
```python
def _is_valid_testcase(tc: dict) -> bool:
    return (
        len(tc.get("title", "").strip()) > 5
        and len(tc.get("steps", "").strip()) > 10
        and tc.get("type") in VALID_TYPES
        and tc.get("priority") in VALID_PRIORITIES
    )
```

---

## 4. Feature Improvements

### 4.1 Figma OAuth 2.0 — Replace Personal Access Token Flow
**Current:** Users paste their Figma PAT in Slack chat (security risk).
**Proposed:** Implement Figma OAuth so users click a link, authorise in browser, and the bot receives a scoped access token — no token ever enters Slack.

**Flow:**
```
User says "generate test cases"
    → Bot sends: "Click here to authorise Figma: https://<server>/auth/figma"
    → User opens browser, clicks Allow
    → OAuth callback stores token (encrypted) against user_id
    → Bot proceeds automatically with the token
```

**Effort:** Medium (needs a small web server for the callback, e.g. Flask)

---

### 4.2 Multi-Format Export — CSV + JSON + PDF
**Current:** Excel only (Slack bot) or Excel + XML (CLI).
**Proposed:** Let users choose their format:

| Format | Use case |
|---|---|
| `.xlsx` | QA teams in Excel / Google Sheets |
| `.csv` | Import into Jira, TestRail, Xray, Zephyr |
| `.json` | API consumers, CI/CD pipelines |
| `.pdf` | Stakeholder review, sprint planning |

In Slack, bot can ask: _"Which format? Reply: excel / csv / json"_

---

### 4.3 Direct Jira / TestRail / Xray Integration
**Current:** Output is a local file that someone manually uploads.
**Proposed:** Auto-push test cases to the project management tool:

```python
# tools/jira_writer.py
class JiraWriter:
    def push_test_cases(self, test_cases, project_key, issue_type="Test"):
        for tc in test_cases:
            self.jira.create_issue({
                "project": project_key,
                "summary": tc["title"],
                "description": f"*Steps:*\n{tc['steps']}\n\n*Expected:*\n{tc['expected_result']}",
                "issuetype": {"name": issue_type},
                "priority": {"name": tc["priority"]},
            })
```

**Config needed:** `JIRA_URL`, `JIRA_TOKEN`, `JIRA_PROJECT_KEY` in `.env`

---

### 4.4 Incremental / Diff Mode — Only Generate for Changed Screens
**Current:** Every run regenerates test cases for all screens, even unchanged ones.
**Proposed:** Track a hash of each screen's content. Only regenerate if the screen changed:

```python
# tools/change_tracker.py
import hashlib, json

def screen_hash(feature: dict) -> str:
    content = json.dumps(feature.get("components", []), sort_keys=True)
    return hashlib.md5(content.encode()).hexdigest()
```

Store hashes in `output/<release>_hashes.json`. On next run, skip screens with matching hashes.
**Benefit:** 10× faster re-runs on large Figma files with minor changes.

---

### 4.5 Slack Bot: Show Progress Bar During Generation
**Current:** Bot sends one message then goes silent for 1–3 minutes. Users don't know if it's still working.

**Proposed:** Edit a message in-place to show real-time progress:
```
⏳ Processing Login Screen (1/5)...
⏳ Processing Dashboard (2/5)...
⏳ Processing Checkout (3/5)...
✅ All done! 127 test cases generated.
```

Use `client.chat_update()` to edit the same message instead of spamming new ones.

---

### 4.6 Test Case Quality Score
**Current:** No way to evaluate if generated test cases are good.
**Proposed:** After generation, run a second Claude call to score each test case:

```json
{
  "title": "Login with empty password",
  "quality_score": 87,
  "quality_notes": "Clear title, explicit steps, good expected result. Missing: no mention of error message text."
}
```

Add `Quality Score` column to Excel. Low-scoring cases (< 60) are highlighted in red.

---

### 4.7 Design Change Slack Alerts
**Current:** Agent only runs when manually triggered.
**Proposed:** Scheduled job (cron) that periodically checks if a tracked Figma file has changed (compare `lastModified` from Figma API). If changed, DM the QA owner with a diff summary and offer to regenerate.

```
🔔 Figma Update Detected — MyApp
• File: Mobile Checkout v2
• Changed: 3 screens (Payment, Confirmation, Error State)
• Last modified: today 14:32

Reply "yes" to regenerate test cases for changed screens.
```

---

### 4.8 Figma Component Library Awareness
**Current:** Treats every component as a flat element. Doesn't understand shared component libraries.
**Proposed:** When a node has `componentId`, look it up in the `components` map of the Figma file. Extract the master component's description and constraints for richer test context.

---

### 4.9 Multi-Language Test Case Output
**Current:** All test cases are in English.
**Proposed:** Add a `LANGUAGE` config option. Pass it to the Claude prompt:
```
Generate test cases in Spanish. Use professional QA terminology.
```
Useful for teams where QA engineers work in different languages.

---

### 4.10 Web Dashboard (Optional Long-Term)
**Current:** CLI + Slack bot only.
**Proposed:** A simple web UI (Flask or FastAPI) where:
- Users paste a Figma URL
- See real-time progress
- Download the Excel/CSV
- Browse previously generated test cases
- Manage releases and compare runs

---

## 5. Missing from `requirements.txt`

Add these:
```
anthropic>=0.40.0          # Replace subprocess claude -p calls
slack-bolt>=1.18.0         # Already used but not pinned
slack-sdk>=3.27.0          # Already used but not pinned
openpyxl>=3.1.0,<4.0       # Pin upper bound for stability
requests>=2.31.0,<3.0      # Pin upper bound
python-dotenv>=1.0.0       # Pin for stability
rich>=13.0.0               # Pin for stability
```

---

## 6. `.env` Keys Needed (Full Reference)

```bash
# === REQUIRED ===
ANTHROPIC_API_KEY=sk-ant-...          # For testcase_generator.py (Anthropic SDK)
SLACK_TOKEN=xoxb-...                  # Bot token — chat:write, files:write scopes
SLACK_APP_TOKEN=xapp-...              # Socket Mode app-level token
SLACK_CHANNEL=U09GDSTA9QA            # Your Slack member ID for DM notifications

# === OPTIONAL ===
FIGMA_API_KEY=figd_...                # Shared org token — if set, users skip key entry
JIRA_URL=https://yourorg.atlassian.net   # For Jira integration (future)
JIRA_TOKEN=...                           # Jira API token (future)
JIRA_PROJECT_KEY=QA                      # Default Jira project (future)
LANGUAGE=English                         # Output language for test cases
```

---

## 7. Architecture Diagram (Current + Proposed)

```
                    ┌─────────────────────────────────┐
                    │         INPUT SOURCES           │
                    └──────────┬──────────────────────┘
                               │
           ┌───────────────────┼───────────────────────┐
           │                   │                       │
    Slack Bot           CLI / /generate           /analyze-figma
    (slack_bot.py)      (main.py)                 (.claude skill)
           │                   │                       │
           └───────────────────┼───────────────────────┘
                               │
              ┌────────────────▼────────────────┐
              │          DESIGN LAYER           │
              │                                 │
              │  FigmaReader (local files)      │
              │  FigmaAPIClient (REST API)      │
              │  FigmaAnalyzer (deep analysis)  │  ← NEW
              └────────────────┬────────────────┘
                               │ enriched features
                               │ (screens + states + interactions)
              ┌────────────────▼────────────────┐
              │       GENERATION LAYER          │
              │                                 │
              │  TestCaseGenerator              │
              │  (Claude Opus 4.6 via SDK)      │  ← PROPOSED CHANGE
              │  Positive + Negative + Edge     │
              └────────────────┬────────────────┘
                               │ test_cases[]
                               │
              ┌────────────────▼────────────────┐
              │         OUTPUT LAYER            │
              │                                 │
              │  ExcelWriter   (.xlsx)          │
              │  XMLWriter     (.xml)           │
              │  [CsvWriter]   (.csv)  FUTURE   │
              │  [JiraWriter]  (API)   FUTURE   │
              └────────────────┬────────────────┘
                               │
              ┌────────────────▼────────────────┐
              │       NOTIFICATION LAYER        │
              │  SlackNotifier (DM / webhook)   │
              │  Slack file upload (xlsx)       │
              └─────────────────────────────────┘
```

---

## 8. Priority Roadmap

| Priority | Task | Effort | Impact |
|---|---|---|---|
| 🔴 Critical | Fix race condition in `sessions` dict (threading.Lock) | 30 min | High |
| 🔴 Critical | Replace `--dangerously-skip-permissions` with Anthropic SDK | 2 hrs | High |
| 🔴 Critical | Use Slack modal for API key input (stop plain-text key in chat) | 2 hrs | High |
| 🟠 High | Add path traversal sanitization on release names | 30 min | High |
| 🟠 High | Fix Figma API pagination | 1 hr | Medium |
| 🟠 High | Fix Excel sheet name sanitization | 15 min | Medium |
| 🟡 Medium | Session persistence (shelve / Redis) | 2 hrs | Medium |
| 🟡 Medium | Retry with exponential backoff for API calls | 1 hr | Medium |
| 🟡 Medium | Progress updates in Slack bot during generation | 1 hr | Medium |
| 🟡 Medium | CSV export for Jira/TestRail import | 2 hrs | High |
| 🟢 Low | Incremental diff mode (skip unchanged screens) | 3 hrs | Medium |
| 🟢 Low | Quality scoring for generated test cases | 2 hrs | Medium |
| 🟢 Low | Figma OAuth 2.0 (replace PAT in Slack) | 1 day | High |
| 🟢 Low | Jira / TestRail direct push | 1 day | High |
| 🟢 Low | Figma change-detection alerts (scheduled) | 1 day | Medium |
| 🔵 Future | Multi-language output | 1 hr | Low |
| 🔵 Future | Web dashboard | 1 week | High |
