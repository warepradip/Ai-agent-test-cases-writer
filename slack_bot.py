#!/usr/bin/env python3
"""
QA Agent Slack Bot — Conversational
=====================================
Senior QA Engineer AI available to ALL Slack employees.

Works in:
  - Personal DMs (just type, no @mention needed)
  - Any channel  (start with @mention, replies continue in thread)

Flow:
  1. Trigger: "generate test cases"
  2. Bot asks for Figma link OR API key
  3. If API key  → ask Team ID → show projects → show files
  4. If link     → fetch file directly
  5. Analyze → generate test cases → export XML → upload to Slack

Required Slack app scopes:
  Bot Token Scopes : chat:write, files:write
  Event subscriptions: message.im, message.channels, message.groups, app_mention
  Socket Mode      : enabled (needs App-Level Token with connections:write)
"""

import difflib
import json
import os
import queue as _queue_mod
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

load_dotenv()

SLACK_BOT_TOKEN  = os.getenv("SLACK_TOKEN")
SLACK_APP_TOKEN  = os.getenv("SLACK_APP_TOKEN")
# User OAuth token — used for file downloads (needs files:read scope).
# If not set, falls back to bot token (requires files:read on the bot scope).
SLACK_USER_TOKEN = os.getenv("SLACK_USER_TOKEN", "")

if not SLACK_BOT_TOKEN:
    print("======  SLACK_TOKEN not set in .env")
    sys.exit(1)
if not SLACK_APP_TOKEN:
    print("====== SLACK_APP_TOKEN not set in .env")
    print("   Get it: api.slack.com/apps → Socket Mode → App-Level Tokens")
    sys.exit(1)

# Bot user ID — fetched once at startup for @mention detection in channel messages
BOT_USER_ID: Optional[str] = None

PROJECT_DIR = str(Path(__file__).parent)
sys.path.insert(0, PROJECT_DIR)

from tools.figma_api import FigmaAPIClient
from tools.figma_analyzer import FigmaAnalyzer
from tools.testcase_generator import TestCaseGenerator
from tools.excel_writer import ExcelWriter
from tools.user_store import get_figma_key, save_figma_key, clear_figma_key

import logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("qa-agent")

app = App(token=SLACK_BOT_TOKEN)


# ── Logging middleware — prints every incoming Slack event ─────────────
@app.middleware
def log_event(payload, next):
    try:
        etype = payload.get("type", "unknown")
        sub   = payload.get("subtype", "")
        # Button/action payloads have user as a dict {"id": "...", "name": "..."}
        raw_user = payload.get("user") or payload.get("event", {}).get("user", "?")
        user = raw_user.get("id", "?") if isinstance(raw_user, dict) else raw_user
        # payload.get("text") can be a dict for button actions — convert to str safely
        raw   = payload.get("text") or payload.get("event", {}).get("text", "") or ""
        text  = str(raw)[:60]
        log.info(f"EVENT  type={etype}{'/' + sub if sub else ''}  user={user}  text={text!r}")
    except Exception:
        pass  # never let logging crash the bot
    next()

# ── States ────────────────────────────────────────────────────────────
IDLE                  = "IDLE"
WAITING_FIGMA_SOURCE  = "WAITING_FIGMA_SOURCE"
WAITING_RELEASE_NAME  = "WAITING_RELEASE_NAME"
WAITING_TEAM_ID       = "WAITING_TEAM_ID"
WAITING_PROJECT       = "WAITING_PROJECT"
WAITING_FILE          = "WAITING_FILE"
WAITING_PAGE          = "WAITING_PAGE"
GENERATING            = "GENERATING"

# ── Session store: key = "user_id:channel_id" ────────────────────────
# Supports multiple users in different channels simultaneously.
# Protected by _sessions_lock to prevent race conditions.
sessions: Dict[str, Dict[str, Any]] = {}
_sessions_lock = threading.RLock()          # FIX #2: thread-safe sessions

# ── Pipeline queue — limits concurrent Figma file fetches to 1 ───────
# Prevents IP-level rate limits when multiple users trigger generation
# at the same time. Waiters see their queue position and are notified
# automatically when their turn arrives.
_PIPELINE_SEM        = threading.Semaphore(1)  # 1 generation at a time
_PIPELINE_QUEUE: "list[tuple]" = []            # [(user, file_key, ts), ...]
_PIPELINE_QUEUE_LOCK = threading.Lock()

# ── Per-user cooldown — prevents a single user from hammering the API ─
_USER_LAST_RUN: Dict[str, float] = {}
_USER_COOLDOWN_SECS = 90   # seconds between pipeline starts per user

# ── Patterns ──────────────────────────────────────────────────────────
FIGMA_URL_RE = re.compile(r"https?://(?:www\.)?figma\.com/(?:file|design|proto)/[A-Za-z0-9_-]+")
API_KEY_RE   = re.compile(r"^(?:figd_[A-Za-z0-9_-]{20,}|[A-Za-z0-9_\-]{40,})$")

# ── Fuzzy trigger detection ────────────────────────────────────────────
# Handles spelling mistakes: "genrate tset casses", "creat testcase", etc.
_ACTION_VOCAB = {"generate", "create", "make", "build", "run", "write", "produce", "draft", "prepare"}
_CASE_VOCAB   = {"cases", "case", "testcase", "testcases"}


def _is_generate_trigger(text: str) -> bool:
    """
    Returns True if the message is asking to generate test cases,
    even with spelling/grammar errors.

    Requires all three: an action word + 'test' + 'case(s)'.
    Uses fuzzy matching (difflib) so typos like 'genrate', 'casses',
    'tset', 'creat' are all accepted.
    """
    t     = text.lower()
    words = re.split(r"\W+", t)

    # Fast path — exact phrase match
    if re.search(r"(?:generate|create|make|build|run|write)\s+test\s+cases?", t):
        return True

    has_action = any(
        difflib.get_close_matches(w, _ACTION_VOCAB, n=1, cutoff=0.72)
        for w in words
    )
    # "test" check: also catches "tset", "testt", words containing "test"
    has_test = "test" in t or any(
        difflib.get_close_matches(w, {"test", "tests"}, n=1, cutoff=0.72)
        for w in words
    )
    has_case = any(
        difflib.get_close_matches(w, _CASE_VOCAB, n=1, cutoff=0.72)
        for w in words
    )

    return has_action and has_test and has_case

# ── Static messages ───────────────────────────────────────────────────
ASK_SOURCE = """\
👋 *QA Test Case Generator*

Choose how to provide your design — *no Figma token needed for Option 3*:

1️⃣ *Figma Design Link*
   Paste a Figma URL → `https://www.figma.com/design/ABC123/My-App`
   _(Requires your Figma API token — I'll ask if I don't have it saved)_

2️⃣ *Figma API Key*
   Figma → Account Settings → Personal Access Tokens
   _(I'll let you browse your projects and pick a file)_

3️⃣ *Upload Screenshots* — no token required!
   Take screenshots of your Figma screens and upload them here directly.
   I'll visually analyse the design and generate test cases from what I see.
   _(Works with any design tool — Figma, Sketch, Adobe XD, web screenshots)_"""

HELP_TEXT = """\
I can only generate QA test cases from UI designs — that's my one job. 🙂

To get started, say `generate test cases` and I'll ask you to share your design via:
• *Figma link* — paste any `figma.com/design/...` URL
• *Screenshots* — upload images directly here (no Figma token needed)
• *Figma API key* — browse and pick a file from your team's projects

I'll generate a colour-coded Excel file with 20–50 test cases covering positive, negative, edge case, and validation scenarios."""


def _session_key(user: str, channel: str) -> str:
    return f"{user}:{channel}"


def _get_session(user: str, channel: str) -> Dict[str, Any]:
    with _sessions_lock:
        return dict(sessions.get(_session_key(user, channel), {}))


def _set_session(user: str, channel: str, data: Dict[str, Any]) -> None:
    with _sessions_lock:
        sessions[_session_key(user, channel)] = data


def _update_session(user: str, channel: str, updates: Dict[str, Any]) -> None:
    """Atomically read-modify-write a session to avoid lost updates."""
    with _sessions_lock:
        key = _session_key(user, channel)
        current = dict(sessions.get(key, {}))
        current.update(updates)
        sessions[key] = current


def _clear_session(user: str, channel: str) -> None:
    with _sessions_lock:
        sessions.pop(_session_key(user, channel), None)


def _is_dm(channel_type: Optional[str], channel: Optional[str] = None) -> bool:
    """True for direct messages and multi-party IMs.
    Falls back to channel ID prefix check ('D' = DM, 'G' never, but check type first).
    """
    if channel_type in ("im", "mpim"):
        return True
    # Fallback: DM channel IDs always start with 'D'
    if channel and channel.startswith("D"):
        return True
    return False


# ── Slack reply helpers ───────────────────────────────────────────────

def _reply(client, channel: str, text: str, thread_ts: Optional[str] = None) -> Optional[str]:
    """
    Post a new message, optionally threaded.
    Returns the ts of the sent message.
    """
    kwargs: Dict[str, Any] = {"channel": channel, "text": text}
    if thread_ts:
        kwargs["thread_ts"] = thread_ts
    try:
        resp = client.chat_postMessage(**kwargs)
        ts   = resp.get("ts")
        log.info(f"SENT   channel={channel}  thread={thread_ts or 'top-level'}  ts={ts}")
        return ts
    except Exception as exc:
        log.error(f"chat_postMessage failed: {exc}")
        return None


def _status_reply(
    client, user: str, channel: str, text: str, thread_ts: Optional[str] = None
) -> Optional[str]:
    """
    For DMs  : update the existing status message in-place so history stays clean.
               Falls back to posting a new message if no status_ts in session.
    For channels: always post new (threaded), same as _reply.
    """
    is_dm = channel.startswith("D") or _is_dm(None, channel)
    session = _get_session(user, channel)
    status_ts = session.get("status_ts") if is_dm else None

    if status_ts:
        try:
            client.chat_update(channel=channel, ts=status_ts, text=text)
            log.info(f"UPDATE channel={channel}  ts={status_ts}")
            return status_ts
        except Exception as exc:
            log.warning(f"chat_update failed ({exc}), falling back to new message")

    # Post new and remember ts for future updates
    ts = _reply(client, channel, text, thread_ts)
    if is_dm and ts:
        _update_session(user, channel, {"status_ts": ts})
    return ts


# ── Event handlers ────────────────────────────────────────────────────

@app.event("app_mention")
def handle_mention(event, client, say):
    """@mention in any channel — reply in thread to keep channel clean."""
    user      = event.get("user")
    channel   = event.get("channel")
    text      = re.sub(r"<@[A-Z0-9]+>", "", event.get("text", "")).strip()
    thread_ts = event.get("thread_ts") or event.get("ts")

    log.info(f"MENTION  user={user}  channel={channel}  text={text[:50]!r}")
    _update_session(user, channel, {"thread_ts": thread_ts})
    _route(client, user, channel, text, thread_ts)


@app.event("message")
def handle_message(event, client, say):
    """
    Handles messages in:
      - DMs (im/mpim) : always processed
      - Channels      : only when user has an active session OR message is an @mention
    """
    # Allow file_share subtype through so image uploads are processed.
    # Block all other subtypes (message_changed, message_deleted, etc.) and bot messages.
    if event.get("bot_id"):
        return
    subtype = event.get("subtype")
    if subtype and subtype != "file_share":
        return

    user         = event.get("user")
    channel      = event.get("channel")
    channel_type = event.get("channel_type")
    text         = event.get("text", "").strip()
    msg_ts       = event.get("ts")

    if not user or not channel:
        return

    # ── Image upload detection ─────────────────────────────────────
    files = event.get("files", [])
    image_files = [
        f for f in files
        if f.get("mimetype", "").startswith("image/")
    ]
    if image_files:
        session = _get_session(user, channel)
        state   = session.get("state", IDLE)
        is_dm   = _is_dm(channel_type, channel)
        if not is_dm and not session:
            return
        thread_ts = None if is_dm else session.get("thread_ts")
        log.info(f"IMAGE_UPLOAD  user={user}  files={len(image_files)}  state={state}")
        if state in (IDLE, WAITING_FIGMA_SOURCE):
            threading.Thread(
                target=_handle_image_upload,
                args=(client, say, user, channel, image_files, text, thread_ts),
                daemon=True,
            ).start()
        return

    if not text:
        return

    session = _get_session(user, channel)
    is_dm   = _is_dm(channel_type, channel)

    log.info(f"MSG  is_dm={is_dm}  user={user}  channel={channel}  text={text[:60]!r}")

    # Detect @mention of the bot in a channel message
    # This is a fallback for when app_mention event is not firing
    bot_mentioned = BOT_USER_ID and f"<@{BOT_USER_ID}>" in text

    if bot_mentioned and not is_dm:
        # Strip the @mention from text and route as a mention
        clean_text = re.sub(r"<@[A-Z0-9]+>", "", text).strip()
        thread_ts  = event.get("thread_ts") or msg_ts
        log.info(f"MENTION_FALLBACK  user={user}  channel={channel}  text={clean_text[:50]!r}")
        _update_session(user, channel, {"thread_ts": thread_ts})
        _route(client, user, channel, clean_text, thread_ts)
        return

    # In channels: only respond if there's an active session (non-mention messages)
    if not is_dm and not session:
        return

    # ── Thread logic ───────────────────────────────────────────────
    # DMs  : never thread — reply directly in the main chat so the
    #        user sees the response immediately without clicking anything.
    # Channels : use thread_ts from session (set by handle_mention).
    if is_dm:
        thread_ts = None
    else:
        thread_ts = session.get("thread_ts") if session else None

    _route(client, user, channel, text, thread_ts)


# ── Router ────────────────────────────────────────────────────────────

def _route(client, user: str, channel: str, text: str, thread_ts: Optional[str]) -> None:
    def say(msg: str) -> None:
        _status_reply(client, user, channel, msg, thread_ts)

    session = _get_session(user, channel)
    state   = session.get("state", IDLE)

    log.info(f"ROUTE  user={user}  state={state}  thread={thread_ts}")

    if state == IDLE:
        # Recovery: if session somehow reset to IDLE but pending images exist, resume flow
        pending_images = session.get("pending_images", [])
        t_lower_idle   = text.strip().strip("`*_~").lower()
        if pending_images and t_lower_idle in ("done", "generate", "go", "start", "ok", "ok done", "that's all", "thats all"):
            log.info(f"ROUTE_RECOVERY  user={user}  pending_images={len(pending_images)} — resuming to WAITING_RELEASE_NAME")
            _update_session(user, channel, {
                "state":             WAITING_RELEASE_NAME,
                "pending_img_count": len(pending_images),
                "suggested_name":    "screenshot_release",
            })
            say(
                f"✅ *Got all {len(pending_images)} screenshot(s)!*\n\n"
                f"What would you like to call this release?\n"
                f"_(e.g. `v2.1_login` or just `ok` to use `screenshot_release`)_"
            )
            return

        if _is_generate_trigger(text):
            # Use _update_session (not _set_session) so status_ts is preserved.
            # This lets _status_reply update the existing message in-place
            # instead of posting a new top-level message every step.
            _update_session(user, channel, {
                "state":     WAITING_FIGMA_SOURCE,
                "channel":   channel,
                "thread_ts": thread_ts,
            })
            say(ASK_SOURCE)
        elif FIGMA_URL_RE.search(text):
            # User pasted a Figma URL while idle — start the flow directly
            _update_session(user, channel, {
                "state":     WAITING_FIGMA_SOURCE,
                "channel":   channel,
                "thread_ts": thread_ts,
            })
            _handle_figma_source(client, say, user, channel, text, thread_ts)
            return
        elif API_KEY_RE.match(text.strip()):
            # User pasted a Figma PAT while idle — save it and advance flow
            _update_session(user, channel, {
                "state":     WAITING_FIGMA_SOURCE,
                "channel":   channel,
                "thread_ts": thread_ts,
            })
            _process_figma_pat(client, say, user, channel, text.strip(), thread_ts, _get_session(user, channel))
            return
        else:
            say(HELP_TEXT)
            return

    elif state == WAITING_FIGMA_SOURCE:
        _handle_figma_source(client, say, user, channel, text, thread_ts)

    elif state == WAITING_RELEASE_NAME:
        _handle_release_name(client, say, user, channel, text, thread_ts)

    elif state == WAITING_TEAM_ID:
        _handle_team_id(client, say, user, channel, text, thread_ts)

    elif state == WAITING_PROJECT:
        _handle_project_selection(client, say, user, channel, text, thread_ts)

    elif state == WAITING_FILE:
        _handle_file_selection(client, say, user, channel, text, thread_ts)

    elif state == WAITING_PAGE:
        _handle_page_selection(client, say, user, channel, text, thread_ts)

    elif state == GENERATING:
        say("⏳ Your test cases are still being generated. Please wait a moment...")


# ── State handlers ────────────────────────────────────────────────────

def _process_figma_pat(
    client, say, user: str, channel: str, api_key: str,
    thread_ts: Optional[str], session: dict
) -> None:
    """Validate a Figma PAT (from modal or typed in chat) and advance the flow."""
    try:
        figma = FigmaAPIClient(api_key)
        me    = figma.verify()
    except Exception as exc:
        say(
            f"❌ *Could not verify your Figma Personal Access Token.*\n\n"
            f"Error: `{exc}`\n\n"
            "Please check the token and try again.\n"
            "_(Figma → Account Settings → Personal Access Tokens)_"
        )
        return

    display_name = me.get("email") or me.get("handle") or ""
    save_figma_key(user, api_key, display_name)
    log.info(f"Saved Figma API key for user {user} ({display_name})")

    pending_key = session.get("pending_file_key")
    if pending_key:
        suggested = session.get("suggested_name") or FigmaAPIClient.extract_release_name(session.get("pending_url", ""))
        _update_session(user, channel, {"pending_api_key": api_key, "suggested_name": suggested})
        say(f"✅ *Figma token verified!*\n• File key: `{pending_key}`\n\n_Fetching pages..._")
        threading.Thread(
            target=_ask_page_selection_bg,
            args=(client, say, user, channel, pending_key, api_key, suggested, None),
            daemon=True,
        ).start()
    else:
        name = me.get("name", "there")
        # Stay in WAITING_FIGMA_SOURCE unless the user explicitly opened browse mode.
        # This fixes: modal token save → user pastes Figma URL → incorrectly routed to
        # _handle_team_id because state was WAITING_TEAM_ID.
        next_state = WAITING_TEAM_ID if session.get("browse_mode") else WAITING_FIGMA_SOURCE
        _update_session(user, channel, {"state": next_state, "api_key": api_key})
        say(
            f"✅ *Figma token verified!* Hello *{name}*. 👋\n\n"
            f"How would you like to pick a design?\n\n"
            f"*Option A — Direct file link* _(easiest)_\n"
            f"Open the Figma file you want → copy the URL from your browser → paste it here.\n"
            f"Works even if files are just shared with you, no team membership needed.\n\n"
            f"*Option B — Browse your team projects*\n"
            f"Open <https://www.figma.com|figma.com> → click your *team name* in the left sidebar → copy the URL → paste it here.\n"
            f"URL looks like: `https://www.figma.com/files/team/987654321/My-Team`\n\n"
            f"_Paste either a file URL or a team URL and I'll take it from there._"
        )


def _handle_figma_source(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:

    session = _get_session(user, channel)
    stripped = text.strip().strip("`*_~")   # strip Slack markdown formatting chars
    t_lower  = stripped.lower()

    # ── Case 0: Screenshots done — user typed "done" ──────────────
    if t_lower in ("done", "generate", "go", "start", "ok done", "that's all", "thats all"):
        pending_images = session.get("pending_images", [])
        if pending_images:
            _update_session(user, channel, {
                "state":             WAITING_RELEASE_NAME,
                "pending_img_count": len(pending_images),
                "suggested_name":    "screenshot_release",
            })
            say(
                f"✅ *Got all {len(pending_images)} screenshot(s)!*\n\n"
                f"What would you like to call this release?\n"
                f"_(e.g. `v2.1_login` or just `ok` to use `screenshot_release`)_"
            )
            return
        # "done" with no images — remind user to upload first
        if session.get("screenshot_mode"):
            say("📸 No screenshots received yet. Please upload your design screenshots first.")
            return

    # ── Case 1: Figma URL ──────────────────────────────────────────
    # Use full text to capture node-id query params too
    url_match = FIGMA_URL_RE.search(text)
    if url_match:
        # Grab the full URL from the original text (including query string)
        figma_url = _extract_full_url(text)
        file_key  = FigmaAPIClient.extract_file_key(figma_url)
        if not file_key:
            say("❌ Could not extract the file key from that URL. Please paste the full Figma link.")
            return

        node_id      = FigmaAPIClient.extract_node_id(figma_url)
        release_name = FigmaAPIClient.extract_release_name(figma_url)
        node_hint    = f"\n• Frame node: `{node_id}`" if node_id else ""

        # Priority: org env key → saved user key → ask for key
        api_key = (
            os.getenv("FIGMA_API_KEY", "")
            or get_figma_key(user)
            or ""
        )

        # Store URL details in session
        _update_session(user, channel, {
            "pending_file_key": file_key,
            "pending_url":      figma_url,
            "pending_node_id":  node_id,
            "suggested_name":   release_name,
        })

        if api_key:
            key_note = "_(using your saved Figma key)_" if not os.getenv("FIGMA_API_KEY") else ""
            _update_session(user, channel, {"pending_api_key": api_key})
            say(f"✅ *Figma file detected!* {key_note}\n• File key: `{file_key}`\n\n_Fetching pages..._")
            # Always fetch pages so the user can confirm/select the right one
            threading.Thread(
                target=_ask_page_selection_bg,
                args=(client, say, user, channel, file_key, api_key, release_name, thread_ts),
                daemon=True,
            ).start()
        else:
            # No API key — ask once, it'll be saved for future sessions
            _update_session(user, channel, {"state": WAITING_FIGMA_SOURCE})
            say(
                f"✅ *Figma link received!*\n\n"
                f"• File key: `{file_key}`{node_hint}\n"
                f"• Suggested release name: `{release_name}`\n\n"
                f"I need your *Figma API key* to fetch this design. "
                f"_I'll save it so you won't need to enter it again._"
            )
            _send_api_key_button(client, channel, user, thread_ts)
        return

    # ── Case 2: Screenshot intent — no Figma token needed ────────────
    # Triggered when user types "upload screenshots", "3", picks option 3,
    # or Slack echoes the button label ":three: *Upload Screenshots*".
    if (
        "screenshot" in t_lower
        or "upload" in t_lower
        or stripped in ("3", "option 3", "3️⃣")
        or ":three:" in t_lower
    ):
        _update_session(user, channel, {"state": WAITING_FIGMA_SOURCE, "screenshot_mode": True})
        say(
            "📸 *Please upload your Figma design screenshots.*\n\n"
            "• Upload one or more screenshots of your screens\n"
            "• I'll analyse them visually and generate test cases\n"
            "• When done, type *`done`* to start generation\n\n"
            "_No Figma token required — works with any design tool._"
        )
        return

    # ── Case 3: PAT typed directly in chat ────────────────────────────
    # Detect figd_... or long alphanumeric token pasted in message text
    if API_KEY_RE.match(stripped) and session.get("pending_file_key"):
        _process_figma_pat(client, say, user, channel, stripped, thread_ts, session)
        return

    # ── Case 4: Figma API key via secure button ────────────────────────
    # If the user has a Figma URL already pending, show them the button.
    if session.get("pending_file_key"):
        _send_api_key_button(client, channel, user, thread_ts)
        return

    # ── Case 4b: Screenshots pending — user typed something unrecognised ──
    # They're in screenshot mode and typed a random message. If it looks like
    # a release name, treat it as one. Otherwise remind them to type "done".
    pending_images = session.get("pending_images", [])
    if pending_images or session.get("screenshot_mode"):
        # Treat input as release name if it looks like one (short, no spaces / typical naming)
        stripped_input = text.strip().strip("`*_~")
        is_release_name = (
            stripped_input
            and len(stripped_input) <= 60
            and not FIGMA_URL_RE.search(stripped_input)
            and not API_KEY_RE.match(stripped_input)
        )
        if pending_images and is_release_name:
            # Treat as release name directly — skip asking
            log.info(f"SCREENSHOT_IMPLICIT_NAME  user={user}  name={stripped_input!r}")
            _handle_release_name(client, say, user, channel, stripped_input, thread_ts)
        else:
            # No images yet or ambiguous — remind user what to do
            count_hint = f"_{len(pending_images)} screenshot(s) received so far._\n\n" if pending_images else ""
            say(
                f"📸 {count_hint}"
                f"Upload your design screenshots, then type *`done`* when finished.\n"
                f"Or type a release name directly to start generating."
            )
        return

    # ── Case 5: User wants to browse their Figma projects ─────────────
    # They need a Team ID flow — start with the secure key modal.
    _update_session(user, channel, {"browse_mode": True})
    _send_api_key_button(client, channel, user, thread_ts)
    return


# ── Screenshot / image upload pipeline ───────────────────────────────

def _handle_image_upload(
    client, say, user: str, channel: str, image_files: list,
    caption: str, thread_ts: Optional[str],
) -> None:
    """
    Downloads images uploaded by the user and runs the image-based
    test case generation pipeline. No Figma token required.
    """
    import tempfile, base64, requests as _req

    caption_clean = re.sub(r"<@[A-Z0-9]+>", "", caption).strip()
    session       = _get_session(user, channel)

    # Download images IMMEDIATELY while the Slack file token is fresh.
    # Storing URLs in session causes them to fail later (auth/expiry issues).
    existing_paths = session.get("pending_images", [])
    new_paths: List[str] = []
    for f in image_files:
        url = f.get("url_private_download") or f.get("url_private")
        if not url:
            continue
        path = _download_slack_image(url)
        if path:
            new_paths.append(path)
        else:
            log.warning(f"IMAGE_UPLOAD  failed to download one file  user={user}")

    all_paths  = existing_paths + new_paths
    screen_num = len(all_paths)

    if not new_paths:
        say("⚠️ Could not download the uploaded image(s). Please try again.")
        return

    # Save accumulated temp file paths (not URLs)
    _update_session(user, channel, {
        "state":         WAITING_FIGMA_SOURCE,
        "pending_images": all_paths,
    })

    say(
        f"📸 *Screenshot {screen_num} received!*\n\n"
        f"Send the next screenshot or type *`done`* when you've uploaded all screens.\n"
        f"_Total so far: {screen_num} screenshot(s)_"
    )


def _download_slack_image(url: str) -> Optional[str]:
    """Download a Slack image to a temp file. Returns the temp file path or None.

    Tries SLACK_USER_TOKEN first (has files:read), falls back to bot token.
    If both return HTML the Slack app is missing the files:read scope.
    """
    import tempfile, requests as _req

    # Prefer user token for downloads — bot token needs explicit files:read scope
    tokens = [t for t in [SLACK_USER_TOKEN, SLACK_BOT_TOKEN] if t]

    for token in tokens:
        try:
            resp = _req.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
            resp.raise_for_status()
            ct   = resp.headers.get("content-type", "")
            size = len(resp.content)

            if size < 100 or "text/html" in ct:
                log.warning(f"IMG_DOWNLOAD  token={token[:12]}...  html/empty response  size={size}")
                continue  # try next token

            log.info(f"IMG_DOWNLOAD OK  token={token[:12]}...  content-type={ct}  size={size}bytes")
            suffix = ".png"
            if "jpeg" in ct or "jpg" in ct:
                suffix = ".jpg"
            elif "gif" in ct:
                suffix = ".gif"
            elif "webp" in ct:
                suffix = ".webp"

            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
            tmp.write(resp.content)
            tmp.close()
            return tmp.name
        except Exception as exc:
            log.warning(f"IMG_DOWNLOAD  token={token[:12]}...  error={exc}")
            continue

    log.error(
        "IMG_DOWNLOAD failed for all tokens — Slack app is missing 'files:read' scope.\n"
        "Fix: api.slack.com/apps → OAuth & Permissions → Bot Token Scopes → add 'files:read' → reinstall app.\n"
        "Quick fix: add SLACK_USER_TOKEN=xoxp-... to .env"
    )
    return None


def _run_image_pipeline_from_paths(
    client, say, user: str, channel: str,
    tmp_paths: List[str], release_name: str, thread_ts: Optional[str],
) -> None:
    """Generate test cases from already-downloaded temp image paths."""
    from pathlib import Path as _Path
    from tools.testcase_generator import TestCaseGenerator
    from tools.excel_writer import ExcelWriter
    import os as _os

    def update_status(msg: str) -> None:
        try:
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=msg)
        except Exception:
            pass

    log.info(f"IMAGE_PIPELINE START  user={user}  release={release_name}  images={len(tmp_paths)}")

    try:
        test_cases = TestCaseGenerator().generate_from_images(tmp_paths, release_name)
    except Exception as exc:
        log.error(f"IMAGE_PIPELINE ERROR  user={user}  error={exc}")
        update_status(f"❌ Test case generation failed.\n\nError: `{str(exc)[:300]}`")
        _clear_session(user, channel)
        return
    finally:
        for p in tmp_paths:
            try:
                _os.unlink(p)
            except Exception:
                pass

    if not test_cases:
        update_status("⚠️ No test cases were generated. The screenshots may not contain clear UI elements.")
        _clear_session(user, channel)
        return

    try:
        xlsx_path = ExcelWriter(release_name).write(test_cases)
    except Exception as exc:
        log.error(f"IMAGE_PIPELINE Excel error: {exc}")
        update_status(f"❌ Could not write Excel file.\n\nError: `{str(exc)[:200]}`")
        _clear_session(user, channel)
        return

    if not _Path(xlsx_path).exists():
        log.error(f"IMAGE_PIPELINE Excel file missing: {xlsx_path}")
        update_status("❌ Excel file was not created. Please try again.")
        _clear_session(user, channel)
        return

    log.info(f"IMAGE_PIPELINE END  user={user}  test_cases={len(test_cases)}")

    try:
        with open(xlsx_path, "rb") as fh:
            client.files_upload_v2(
                channel=channel,
                file=fh,
                filename=_Path(xlsx_path).name,
                title=f"{release_name} — QA Test Cases ({len(test_cases)} tests)",
                initial_comment=(
                    f"✅ *Done!* Generated *{len(test_cases)} test cases* for `{release_name}` "
                    f"from {len(tmp_paths)} screenshot(s). 🎉"
                ),
            )
        log.info(f"IMAGE_PIPELINE UPLOAD SUCCESS  file={_Path(xlsx_path).name}")
    except Exception as exc:
        log.error(f"IMAGE_PIPELINE upload error: {exc}")
        update_status(
            f"✅ *{len(test_cases)} test cases generated!*\n\n"
            f"File saved at: `{xlsx_path}`\n_(Upload to Slack failed: {exc})_"
        )

    _clear_session(user, channel)


def _run_image_pipeline(
    client, say, user: str, channel: str,
    image_files: list, release_name: str, thread_ts: Optional[str],
) -> None:
    """Legacy wrapper: downloads image_files then calls _run_image_pipeline_from_paths."""
    from pathlib import Path as _Path

    def update_status(msg: str) -> None:
        try:
            client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=msg)
        except Exception:
            pass

    tmp_paths = []
    for f in image_files:
        url = f.get("url_private_download") or f.get("url_private")
        if url:
            path = _download_slack_image(url)
            if path:
                tmp_paths.append(path)

    if not tmp_paths:
        update_status("❌ Could not download the uploaded images. Please try again.")
        _clear_session(user, channel)
        return

    _run_image_pipeline_from_paths(client, say, user, channel, tmp_paths, release_name, thread_ts)


# ── FIX #3: Secure API key entry via Slack modal ─────────────────────
# The key is typed into a private modal dialog, never into a message.
# Modal input is not stored in Slack message history.

MODAL_CALLBACK_ID = "figma_key_modal"
MODAL_BLOCK_ID    = "api_key_block"
MODAL_ACTION_ID   = "api_key_input"


def _send_api_key_button(
    client, channel: str, user: str, thread_ts: Optional[str]
) -> None:
    """
    Show the Figma Personal Access Token button.
    For DMs: update the existing status message in-place (no new history entry).
    For channels: post new threaded message.
    """
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "🔑 *Figma Personal Access Token Required*\n\n"
                    "To access your design I need your Figma Personal Access Token.\n"
                    "Click the button below to enter it securely — "
                    "it will *never appear in your Slack messages*.\n"
                    "_I'll save it so you won't need to enter it again._"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "🔑 Enter Token Securely"},
                    "style": "primary",
                    "action_id": "open_figma_key_modal",
                    "value": f"{user}|{channel}|{thread_ts or ''}",
                }
            ],
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "📌 *Figma → Account Settings → Personal Access Tokens*\n"
                        "Your token is stored locally on the server and never logged."
                    ),
                }
            ],
        },
    ]

    fallback_text = "🔑 Figma Personal Access Token required — click to enter securely."
    is_dm = channel.startswith("D")
    session = _get_session(user, channel)
    status_ts = session.get("status_ts") if is_dm else None

    if status_ts:
        # Update the existing message in-place — no new history entry
        try:
            client.chat_update(
                channel=channel,
                ts=status_ts,
                text=fallback_text,
                blocks=blocks,
            )
            log.info(f"UPDATE(button) channel={channel}  ts={status_ts}")
            return
        except Exception as exc:
            log.warning(f"chat_update(button) failed ({exc}), posting new")

    # Fallback: post new message
    kwargs: Dict[str, Any] = {"channel": channel, "text": fallback_text, "blocks": blocks}
    if thread_ts:
        kwargs["thread_ts"] = thread_ts
    resp = client.chat_postMessage(**kwargs)
    ts = resp.get("ts")
    if is_dm and ts:
        _update_session(user, channel, {"status_ts": ts})


@app.action("open_figma_key_modal")
def handle_open_modal(ack, body, client) -> None:
    """User clicked the 'Enter API Key Securely' button — open the modal."""
    ack()
    trigger_id = body.get("trigger_id")
    if not trigger_id:
        return

    # Encode session context into private_metadata (user|channel|thread_ts)
    value = body.get("actions", [{}])[0].get("value", "||")
    client.views_open(
        trigger_id=trigger_id,
        view={
            "type":             "modal",
            "callback_id":      MODAL_CALLBACK_ID,
            "private_metadata": value,
            "title":            {"type": "plain_text", "text": "Enter Figma Token"},
            "submit":           {"type": "plain_text", "text": "Submit"},
            "close":            {"type": "plain_text", "text": "Cancel"},
            "blocks": [
                {
                    "type":     "input",
                    "block_id": MODAL_BLOCK_ID,
                    "label":    {
                        "type": "plain_text",
                        "text": "Personal Access Token",
                    },
                    "element": {
                        "type":        "plain_text_input",
                        "action_id":   MODAL_ACTION_ID,
                        "placeholder": {"type": "plain_text", "text": "figd_...  or  your token"},
                        "multiline":   False,
                    },
                    "hint": {
                        "type": "plain_text",
                        "text": (
                            "Figma → Account Settings → Personal Access Tokens. "
                            "Saved securely on the server — you won't need to enter it again."
                        ),
                    },
                }
            ],
        },
    )


@app.view(MODAL_CALLBACK_ID)
def handle_modal_submission(ack, body, client) -> None:
    """User submitted the Figma API key via the secure modal."""
    ack()

    # Extract the key from modal state
    api_key: str = (
        body.get("view", {})
        .get("state", {})
        .get("values", {})
        .get(MODAL_BLOCK_ID, {})
        .get(MODAL_ACTION_ID, {})
        .get("value", "")
        or ""
    ).strip()

    # Recover session context from private_metadata
    meta   = body.get("view", {}).get("private_metadata", "||")
    parts  = meta.split("|", 2)
    user   = parts[0] if len(parts) > 0 else body.get("user", {}).get("id", "")
    channel = parts[1] if len(parts) > 1 else ""
    thread_ts: Optional[str] = parts[2] if len(parts) > 2 and parts[2] else None

    def say(text: str) -> None:
        _status_reply(client, user, channel, text, thread_ts)

    if not api_key:
        say("❌ No token received. Please try the button again.")
        return

    session = _get_session(user, channel)
    _process_figma_pat(client, say, user, channel, api_key, thread_ts, session)


def _ask_page_selection_bg(
    client, say, user: str, channel: str, file_key: str, api_key: str,
    release_name: str, thread_ts: Optional[str]
) -> None:
    """
    Background version of page selection fetch.
    Runs in a separate thread so it never blocks the Bolt event handler.
    """
    log.info(f"PAGE_FETCH START  user={user}  file={file_key}")
    try:
        figma = FigmaAPIClient(api_key)
        pages = figma.get_file_pages(file_key)
        log.info(f"PAGE_FETCH OK  user={user}  pages={len(pages)}")
    except Exception as exc:
        log.error(f"PAGE_FETCH ERROR  user={user}  error={exc}")
        err_str = str(exc)
        if "FIGMA_RATE_LIMIT_429" in err_str or "429" in err_str or "rate limit" in err_str.lower():
            # Extract wait hint from structured error if available
            wait_hint = ""
            if "FIGMA_RATE_LIMIT_429|" in err_str:
                wait_hint = err_str.split("FIGMA_RATE_LIMIT_429|", 1)[1]
            say(
                f"⏳ *Figma rate limit hit — your IP is temporarily blocked.*\n\n"
                f"{'`' + wait_hint + '`' + chr(10) + chr(10) if wait_hint else ''}"
                f"⚠️ *Creating a new token will NOT help* — Figma blocks by IP address, not by token.\n\n"
                f"*What to do:*\n"
                f"• Wait for the block to lift (usually 1–2 hours from the last request)\n"
                f"• Then try again with the same URL\n\n"
                f"_Or if you need it urgently: connect to a different network or VPN and generate a fresh Figma token on that network._"
            )
        elif "timed out" in err_str.lower() or "timeout" in err_str.lower() or "20s" in err_str:
            say(f"⏳ *Figma is taking too long to respond.*\n\nThe file may be very large. Please wait a moment and try again.")
            _clear_session(user, channel)
        elif (
            "401" in err_str
            or "403" in err_str
            or "invalid figma api key" in err_str.lower()
            or "insufficient permissions" in err_str.lower()
            or "invalid token" in err_str.lower()
        ):
            # Key is expired or missing — clear it and re-prompt
            _update_session(user, channel, {
                "state":            WAITING_FIGMA_SOURCE,
                "api_key":          None,
                "pending_file_key": file_key,
                "pending_node_id":  _get_session(user, channel).get("pending_node_id"),
            })
            # Also clear from persistent user store so stale key isn't reused
            try:
                from tools.user_store import clear_figma_key
                clear_figma_key(user)
            except Exception:
                pass
            say(
                "❌ *Figma rejected your API token.* Here's what to check:\n\n"
                "*Reason 1 — You don't have access to this file*\n"
                "• Open Figma in your browser and try to open the same link\n"
                "• If you can't open it → ask the file owner to share it with you\n"
                "• Your token can only access files your Figma account can see\n\n"
                "*Reason 2 — Wrong token or wrong Figma account*\n"
                "• Make sure you generated the token from the same account that has access to the file\n"
                "• If you have a personal and a work Figma account, check you're using the right one\n\n"
                "*Reason 3 — Token was copied incorrectly*\n"
                "• Go to Figma → Profile picture → Settings → Personal Access Tokens\n"
                "• Delete the old token and generate a fresh one\n"
                "• Copy the full `figd_...` token carefully before the page refreshes\n\n"
                "Once you have a valid token, click the button below to enter it securely 👇"
            )
            _send_api_key_button(client, channel, user, thread_ts)
        else:
            say(f"❌ Could not fetch file pages.\n\nError: `{err_str[:200]}`")
            _clear_session(user, channel)
        return

    if not pages:
        log.warning(f"PAGE_FETCH no pages found  user={user}")
        _update_session(user, channel, {"state": WAITING_RELEASE_NAME})
        say(
            f"What would you like to call this release?\n"
            f"_(Reply with a name or just `ok` to use `{release_name}`)_"
        )
        return

    if len(pages) == 1:
        # Only one page — auto-select
        _update_session(user, channel, {
            "state":          WAITING_RELEASE_NAME,
            "selected_page":  pages[0],
            "suggested_name": _sanitize_release_name(pages[0]["name"]),
        })
        say(
            f"What would you like to call this release?\n"
            f"_(Reply with a name or just `ok` to use `{_sanitize_release_name(pages[0]['name'])}`)_"
        )
        return

    _update_session(user, channel, {"state": WAITING_PAGE, "pages": pages})

    lines = [
        "📄 *This file has multiple pages (releases):*\n\n"
        "Which page do you want to generate test cases for?\n"
        "Reply with the *number*:\n"
    ]
    for idx, page in enumerate(pages, 1):
        lines.append(f"*{idx}.* {page['name']}")
    say("\n".join(lines))



def _sanitize_release_name(name: str) -> str:
    import re as _re
    clean = _re.sub(r"[^\w\s\-]", "", name)
    clean = _re.sub(r"\s+", "_", clean.strip())
    return clean[:60] or "figma_release"


def _handle_page_selection(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:
    """User picked a page number from the list."""
    session = _get_session(user, channel)
    pages: List[Dict] = session.get("pages", [])
    try:
        idx = int(text.strip()) - 1
        assert 0 <= idx < len(pages)
    except (ValueError, AssertionError):
        say(f"❓ Please reply with a number between *1* and *{len(pages)}*.")
        return

    page         = pages[idx]
    release_name = _sanitize_release_name(page["name"])
    file_key     = session.get("pending_file_key", "")
    api_key      = session.get("pending_api_key", "")
    node_id      = page["id"]   # page ID becomes the node_id for generation

    if not file_key or not api_key:
        say("❌ Session expired. Please share the Figma link again.")
        _clear_session(user, channel)
        return

    _update_session(user, channel, {"state": GENERATING, "release_name": release_name})
    say(
        f"✅ *Page selected:* _{page['name']}_\n\n"
        f"☕ *Grab a tea and chill!*\n"
        f"_I'm generating your test cases for `{release_name}` — "
        f"this takes 1–3 minutes. I'll upload the Excel when done._"
    )
    _launch_pipeline(client, channel, user, file_key, release_name, api_key, thread_ts, node_id)


def _handle_release_name(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:
    """User replied with their preferred release name after sharing a Figma URL or images."""
    session = _get_session(user, channel)

    # Accept "ok" / "yes" / empty → use the suggested name
    raw = text.strip()
    if raw.lower() in ("ok", "yes", "y", "sure", "use it", "fine", ""):
        release_name = session.get("suggested_name", "screenshot_release")
    else:
        # Sanitize whatever the user typed
        import re as _re
        release_name = _re.sub(r"[^\w\s\-]", "", raw)
        release_name = _re.sub(r"\s+", "_", release_name.strip())[:60]
        if not release_name:
            say("❓ That doesn't look like a valid release name. Please try again (e.g. `v2.1_login`).")
            return

    # ── Image path: pending screenshots already downloaded to temp files ──
    pending_images = session.get("pending_images", [])
    if pending_images:
        img_count = len(pending_images)
        say(
            f"🖼️ *Analysing {img_count} screenshot(s)...*\n"
            f"• Release: `{release_name}`\n\n"
            f"_Visually inspecting the design — this takes 1–3 minutes._"
        )
        _update_session(user, channel, {"state": GENERATING, "release_name": release_name})
        # Images are already downloaded to temp paths — pass directly
        threading.Thread(
            target=_run_image_pipeline_from_paths,
            args=(client, say, user, channel, pending_images, release_name, thread_ts),
            daemon=True,
        ).start()
        return

    file_key  = session.get("pending_file_key", "")
    node_id   = session.get("pending_node_id")
    api_key   = session.get("pending_api_key", "")

    if not file_key:
        say("❌ Session expired. Please share the Figma link again.")
        _clear_session(user, channel)
        return

    # If no org API key stored, we need the user's personal key
    if not api_key:
        _update_session(user, channel, {
            "state":        WAITING_FIGMA_SOURCE,   # stay in source state for key modal
            "release_name": release_name,
        })
        _send_api_key_button(client, channel, user, thread_ts)
        return

    # All info collected — kick off generation
    node_hint = f"\n• Frame node: `{node_id}`" if node_id else ""
    _update_session(user, channel, {"state": GENERATING, "release_name": release_name})
    say(
        f"🚀 *Starting test case generation!*\n\n"
        f"• Release: `{release_name}`{node_hint}\n\n"
        f"_{'Fetching the specific frame' if node_id else 'Fetching full file'} and generating test cases — "
        f"this takes 1–3 minutes. I'll upload the Excel when done._"
    )
    _launch_pipeline(client, channel, user, file_key, release_name, api_key, thread_ts, node_id)


def _handle_team_id(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:
    session = _get_session(user, channel)
    api_key = session.get("api_key", "")

    # ── Path A: direct Figma file/design URL ──────────────────────────
    file_key = FigmaAPIClient.extract_file_key(text)
    if file_key:
        figma_url    = _extract_full_url(text) or text.strip()
        node_id      = FigmaAPIClient.extract_node_id(figma_url)
        release_name = FigmaAPIClient.extract_release_name(figma_url)
        node_hint    = f"\n• Frame node: `{node_id}`" if node_id else ""
        _update_session(user, channel, {
            "pending_file_key": file_key,
            "pending_url":      figma_url,
            "pending_node_id":  node_id,
            "pending_api_key":  api_key,
            "suggested_name":   release_name,
        })
        say(f"✅ *Figma file detected!*\n• File key: `{file_key}`\n\n_Fetching pages..._")
        threading.Thread(
            target=_ask_page_selection_bg,
            args=(client, say, user, channel, file_key, api_key, release_name, thread_ts),
            daemon=True,
        ).start()
        return

    # ── Path B: "Recents / Shared with me" URL — not supported ────────
    if "recents" in text or "fuid=" in text:
        say(
            "⚠️ *That's the Recents/Shared-with-me page* — Figma's API doesn't support listing files from there.\n\n"
            "Instead, open the *specific Figma file* you want to test:\n"
            "1. Click on the file to open it\n"
            "2. Copy the URL from your browser (it will look like `figma.com/design/ABC123/...`)\n"
            "3. Paste it here\n\n"
            "_You don't need to be a team member — just having the file shared with you is enough._"
        )
        return

    # ── Path C: team page URL or raw team ID ──────────────────────────
    team_id = FigmaAPIClient.extract_team_id_from_url(text)
    if not team_id:
        say(
            "❓ *I couldn't recognise that URL.*\n\n"
            "Please paste one of these:\n\n"
            "*Option A — Direct file link* _(works for shared files too)_\n"
            "Open the Figma file → copy URL → paste here.\n"
            "Looks like: `https://www.figma.com/design/ABC123/My-Design`\n\n"
            "*Option B — Team page URL*\n"
            "Open Figma → click your team in the sidebar → copy URL → paste here.\n"
            "Looks like: `https://www.figma.com/files/team/987654321/My-Team`"
        )
        return

    say(f"🔍 _Fetching projects for team `{team_id}`..._")

    try:
        figma    = FigmaAPIClient(api_key)
        projects = figma.get_team_projects(team_id)
    except Exception as exc:
        say(
            f"❌ *Could not fetch projects.*\n\nError: `{exc}`\n\n"
            "This usually means you are *not a member* of that Figma team.\n\n"
            "If files were just *shared with you* (not through a team), use a direct file link instead:\n"
            "1. Open the specific Figma file\n"
            "2. Copy the URL from your browser\n"
            "3. Paste it here"
        )
        return

    if not projects:
        say(
            "⚠️ No projects found in that team.\n\n"
            "If the files you want are *shared directly with you* (not in a team project), "
            "open the file, copy the URL, and paste it here instead."
        )
        return

    _update_session(user, channel, {"state": WAITING_PROJECT, "projects": projects, "team_id": team_id})

    lines = ["📁 *Projects in your Figma team:*\n\nReply with the *number* to select a project:\n"]
    for idx, proj in enumerate(projects, 1):
        lines.append(f"*{idx}.* {proj['name']}")
    say("\n".join(lines))


def _handle_project_selection(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:
    session  = _get_session(user, channel)
    projects: List[Dict] = session.get("projects", [])
    try:
        idx = int(text.strip()) - 1
        assert 0 <= idx < len(projects)
    except (ValueError, AssertionError):
        say(f"❓ Please reply with a number between *1* and *{len(projects)}*.")
        return

    selected = projects[idx]
    api_key  = session.get("api_key", "")
    _update_session(user, channel, {"selected_project": selected})

    say(f"✅ Selected: *{selected['name']}*\n\n_Fetching files..._")

    try:
        figma = FigmaAPIClient(api_key)
        files = figma.get_project_files(selected["id"])
    except Exception as exc:
        say(f"❌ Failed to fetch files.\n\nError: `{exc}`")
        return

    if not files:
        say("⚠️ No files found in that project. Please choose a different project.")
        _update_session(user, channel, {"state": WAITING_PROJECT})
        return

    _update_session(user, channel, {"state": WAITING_FILE, "files": files})

    lines = [f"📄 *Files in {selected['name']}:*\n\nReply with the *file number*:\n"]
    for idx, f in enumerate(files, 1):
        lines.append(f"*{idx}.* {f['name']}")
    say("\n".join(lines))


def _handle_file_selection(
    client, say, user: str, channel: str, text: str, thread_ts: Optional[str]
) -> None:
    session = _get_session(user, channel)
    files: List[Dict] = session.get("files", [])
    try:
        idx = int(text.strip()) - 1
        assert 0 <= idx < len(files)
    except (ValueError, AssertionError):
        say(f"❓ Please reply with a number between *1* and *{len(files)}*.")
        return

    selected_file = files[idx]
    api_key       = session.get("api_key", "")
    release_name  = selected_file["name"].replace(" ", "_")[:50]

    _update_session(user, channel, {"state": GENERATING, "release_name": release_name})

    say(
        f"⏳ *Starting test case generation*\n\n"
        f"• File: *{selected_file['name']}*\n"
        f"• Release: `{release_name}`\n\n"
        f"_Generating — this takes 1–3 minutes. I'll upload the Excel file when done._"
    )
    _launch_pipeline(client, channel, user, selected_file["key"], release_name, api_key, thread_ts)


# ── Pipeline ──────────────────────────────────────────────────────────

def _launch_pipeline(
    client,
    channel: str,
    user: str,
    file_key: str,
    release_name: str,
    api_key: str,
    thread_ts: Optional[str],
    node_id: Optional[str] = None,
) -> None:
    threading.Thread(
        target=_run_pipeline_queued,
        args=(client, channel, user, file_key, release_name, api_key, thread_ts, node_id),
        daemon=True,
    ).start()


def _run_pipeline_queued(
    client,
    channel: str,
    user: str,
    file_key: str,
    release_name: str,
    api_key: str,
    thread_ts: Optional[str],
    node_id: Optional[str],
) -> None:
    """
    Wraps _run_pipeline with:
    - Per-user cooldown (90s between runs) to prevent hammering
    - Global semaphore so only 1 Figma file fetch runs at a time
    - Queue position message shown to users who have to wait
    """
    # ── Per-user cooldown ─────────────────────────────────────────────
    now = time.time()
    with _PIPELINE_QUEUE_LOCK:
        last = _USER_LAST_RUN.get(user, 0)
        if now - last < _USER_COOLDOWN_SECS:
            remaining = int(_USER_COOLDOWN_SECS - (now - last))
            _clear_session(user, channel)
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=(
                    f"⏳ *Please wait {remaining}s before starting another generation.*\n"
                    f"_This protects the shared Figma API connection for all users._"
                ),
            )
            return

    # ── Add to visible queue ──────────────────────────────────────────
    ticket = (user, file_key, time.time())
    with _PIPELINE_QUEUE_LOCK:
        _PIPELINE_QUEUE.append(ticket)
        pos = len(_PIPELINE_QUEUE)

    if pos > 1:
        client.chat_postMessage(
            channel=channel,
            thread_ts=thread_ts,
            text=(
                f"⏳ *You're in the queue — position {pos}.*\n"
                f"_{pos - 1} generation(s) ahead of you. I'll start yours automatically._"
            ),
        )

    # ── Wait for semaphore (block until previous generation finishes) ─
    _PIPELINE_SEM.acquire()

    # Remove from visible queue; record start time for cooldown
    with _PIPELINE_QUEUE_LOCK:
        try:
            _PIPELINE_QUEUE.remove(ticket)
        except ValueError:
            pass
        _USER_LAST_RUN[user] = time.time()

    if pos > 1:
        client.chat_postMessage(
            channel=channel,
            thread_ts=thread_ts,
            text="▶️ *Your turn! Starting test case generation now...*",
        )

    try:
        _run_pipeline(client, channel, user, file_key, release_name, api_key, thread_ts, node_id)
    except Exception as exc:
        import traceback
        log.error(f"PIPELINE CRASH  user={user}  error={exc}\n{traceback.format_exc()}")
        try:
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text=f"❌ *An unexpected error crashed the pipeline.*\n\nError: `{exc}`\n\nPlease try again.",
            )
        except Exception:
            pass
    finally:
        _PIPELINE_SEM.release()


def _run_pipeline(
    client,
    channel: str,
    user: str,
    file_key: str,
    release_name: str,
    api_key: str,
    thread_ts: Optional[str],
    node_id: Optional[str] = None,
) -> None:
    start = datetime.now()
    log.info(f"PIPELINE START  user={user}  release={release_name}  file={file_key}  node={node_id}")

    # Single status message that gets edited in-place throughout the pipeline
    status_ts: Optional[str] = None

    def post(text: str) -> None:
        """Post a new message (used for final result / errors)."""
        _reply(client, channel, text, thread_ts)

    def update_status(text: str) -> None:
        """Edit the running status message in-place. Creates it on first call."""
        nonlocal status_ts
        if status_ts:
            try:
                client.chat_update(channel=channel, ts=status_ts, text=text)
                log.info(f"STATUS_UPDATE  ts={status_ts}")
                return
            except Exception:
                pass
        status_ts = _reply(client, channel, text, thread_ts)

    # ── Step 1: Fetch Figma data ──────────────────────────────────
    update_status(f"⏳ *Fetching design from Figma...*\n_File: `{file_key}`_")

    try:
        figma = FigmaAPIClient(api_key)
        if node_id:
            file_data = figma.get_file_nodes(file_key, node_id)
        else:
            file_data = figma.get_file(file_key)
    except Exception as exc:
        err_str = str(exc)
        if "FIGMA_RATE_LIMIT_429" in err_str or "429" in err_str or "rate limit" in err_str.lower():
            wait_hint = ""
            if "FIGMA_RATE_LIMIT_429|" in err_str:
                wait_hint = err_str.split("FIGMA_RATE_LIMIT_429|", 1)[1]
            update_status(
                f"⏳ *Figma rate limit hit — your IP is temporarily blocked.*\n\n"
                f"{'`' + wait_hint + '`' + chr(10) + chr(10) if wait_hint else ''}"
                f"⚠️ *Creating a new token will NOT help* — Figma blocks by IP address, not by token.\n\n"
                f"Wait 1–2 hours from your last request, then try again."
            )
        elif "403" in err_str:
            update_status(
                f"❌ *Invalid Figma API key.*\n\n"
                f"Your token may have expired. Generate a new one:\n"
                f"Figma → Profile → Settings → Personal Access Tokens."
            )
        elif "404" in err_str:
            update_status(
                f"❌ *Figma file not found.*\n\n"
                f"Make sure you copied the correct design file URL — not a team or recents page."
            )
        else:
            update_status(
                f"❌ *Unable to access Figma file.*\n\n"
                f"Please verify your API key or design link.\n\n"
                f"Error: `{err_str[:300]}`"
            )
        _clear_session(user, channel)
        return

    file_name = file_data.get("name", release_name)

    # ── Step 2: Deep design analysis ─────────────────────────────
    update_status(f"🔍 *Analysing design:* _{file_name}_\n_Reading screens, states and interactions..._")

    analyzer    = FigmaAnalyzer(file_data, release_name)
    design_data = analyzer.analyze()
    features    = design_data.get("features", [])
    state_count = sum(len(f.get("states", [])) for f in features)
    iact_count  = sum(len(f.get("interactions", [])) for f in features)

    base_analysis_msg = (
        f"✅ *Design analysed:* _{file_name}_\n"
        f"• Screens: *{len(features)}*\n"
        f"• States detected: *{state_count}* (error, disabled, loading, …)\n"
        f"• Prototype interactions: *{iact_count}*\n\n"
    )
    update_status(
        base_analysis_msg
        + "🤖 *Generating test cases...*\n"
          "☕ _Grab a tea and chill — I'll drop the Excel file here when done._"
    )

    # ── Step 3: Generate test cases ───────────────────────────────
    # Per-feature callback — updates Slack status after each screen is done
    def _on_feature_done(idx: int, total: int, name: str, count: int) -> None:
        update_status(
            base_analysis_msg
            + f"🤖 *Generating test cases...* ({idx}/{total} screens done)\n"
              f"_Last: {name} — {count} cases_\n"
              f"☕ _Almost there!_"
        )

    try:
        test_cases = TestCaseGenerator().generate(design_data, status_callback=_on_feature_done)
    except Exception as exc:
        update_status(f"❌ *Test case generation failed.*\n\nError: `{exc}`")
        _clear_session(user, channel)
        return

    if not test_cases:
        update_status(
            "⚠️ *No test cases were generated.*\n\n"
            "The Figma file may not have enough structured content (frames, components).\n"
            "Try a file with more detailed screens."
        )
        _clear_session(user, channel)
        return

    # ── Step 4: Export to Excel ────────────────────────────────────
    update_status(
        f"✅ *Design analysed:* _{file_name}_\n"
        f"• Screens: *{len(features)}*\n"
        f"• States detected: *{state_count}* (error, disabled, loading, …)\n"
        f"• Prototype interactions: *{iact_count}*\n\n"
        f"📊 *Exporting {len(test_cases)} test cases to Excel...*"
    )
    try:
        excel_path = ExcelWriter(release_name).write(test_cases)
    except Exception as exc:
        update_status(f"❌ *Excel export failed.*\n\nError: `{exc}`")
        _clear_session(user, channel)
        return

    # ── Step 5: Build summary ──────────────────────────────────────
    elapsed   = round((datetime.now() - start).total_seconds())

    # Count by type
    type_counts: Dict[str, int] = {}
    for tc in test_cases:
        t = tc.get("type", "Other")
        type_counts[t] = type_counts.get(t, 0) + 1
    type_breakdown = "  ".join(f"*{t}:* {n}" for t, n in sorted(type_counts.items()))

    # Count by screen
    screen_breakdown = "\n".join(
        f"  • *{feat}:* {sum(1 for t in test_cases if t.get('feature') == feat)} cases"
        for feat in dict.fromkeys(t.get("feature", "") for t in test_cases)
    )

    summary = (
        f"✅ *QA Test Cases Ready*\n\n"
        f"• *Figma File:* _{file_name}_\n"
        f"• *Release:* `{release_name}`\n"
        f"• *Screens Analysed:* {len(features)}\n"
        f"• *Total Test Cases:* {len(test_cases)}\n"
        f"• *Types:* {type_breakdown}\n"
        f"• *Time:* {elapsed}s\n"
        f"• *Generated:* {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        f"*Breakdown by screen:*\n{screen_breakdown}"
    )

    # ── Step 6: Upload Excel to Slack ──────────────────────────────
    try:
        upload_kwargs: Dict[str, Any] = {
            "channel": channel,
            "filename": Path(excel_path).name,
            "title": f"{release_name} — QA Test Cases",
            "initial_comment": summary,
        }
        if thread_ts:
            upload_kwargs["thread_ts"] = thread_ts

        with open(excel_path, "rb") as f:
            upload_kwargs["file"] = f
            client.files_upload_v2(**upload_kwargs)
    except Exception:
        # Fallback: send summary as plain message
        post(
            f"{summary}\n\n"
            f"📎 *File saved on server:* `{excel_path}`\n"
            f"_(Upload failed — ensure the bot has `files:write` scope)_"
        )

    _clear_session(user, channel)


# ── Helpers ───────────────────────────────────────────────────────────

def _extract_full_url(text: str) -> str:
    """Extract full Figma URL including query string from a Slack message."""
    # Slack wraps URLs in angle brackets: <https://...>
    slack_url = re.search(r"<(https?://(?:www\.)?figma\.com/[^>|]+)", text)
    if slack_url:
        return slack_url.group(1)
    # Plain URL fallback
    plain_url = re.search(r"https?://(?:www\.)?figma\.com/\S+", text)
    if plain_url:
        return plain_url.group(0).rstrip(")")
    return text.strip()


def _release_name_from_url(url: str) -> str:
    """Kept for backwards compatibility — delegates to FigmaAPIClient."""
    return FigmaAPIClient.extract_release_name(url)


# ── Global error handler — logs errors, keeps bot alive ───────────────

@app.error
def handle_app_error(error, body, logger):
    import traceback
    logger.error(f"App error: {error}\n{traceback.format_exc()}")



# ── Entry point with auto-reconnect ───────────────────────────────────

def _start_bot() -> None:
    import shutil, time

    figma_key_status = "shared org key set ✓" if os.getenv("FIGMA_API_KEY") else "not set — users will enter their own"
    _claude_fallbacks = [
        "/Users/pradipware/.local/bin/claude",
        "/opt/homebrew/bin/claude",
        "/usr/local/bin/claude",
    ]
    claude_cli = shutil.which("claude") or next(
        (p for p in _claude_fallbacks if os.path.isfile(p) and os.access(p, os.X_OK)), None
    )
    gen_mode         = "Claude Pro CLI (no API charges)" if not os.getenv("ANTHROPIC_API_KEY") else "Anthropic SDK"

    print("=" * 60)
    print("  QA Agent Slack Bot — Starting")
    print("=" * 60)
    print(f"  Generator  : {gen_mode}")
    print(f"  Claude CLI : {claude_cli or '✗ NOT FOUND'}")
    print(f"  Figma key  : {figma_key_status}")
    print()
    print("  Teammates can use the bot by:")
    print("  • DM @QA-Agent directly → type 'generate test cases'")
    print("  • In any channel        → @QA-Agent generate test cases")
    print()
    print("  Running on YOUR machine, YOUR Claude Pro plan.")
    print("  No API charges. No setup needed for your team.")
    print("=" * 60)
    print()

    if not claude_cli and not os.getenv("ANTHROPIC_API_KEY"):
        print("  WARNING: claude CLI not found. Generation will fail.")
        print()

    # Fetch bot user ID once at startup (used for @mention fallback detection)
    global BOT_USER_ID
    try:
        auth = app.client.auth_test()
        BOT_USER_ID = auth.get("user_id")
        log.info(f"Bot user ID: {BOT_USER_ID}  ({auth.get('user')})")
    except Exception as exc:
        log.warning(f"Could not fetch bot user ID: {exc}")

    # Auto-reconnect loop — handles ConnectionResetError and other drops
    attempt = 0
    while True:
        try:
            attempt += 1
            if attempt > 1:
                print(f"  Reconnecting... (attempt {attempt})")
            handler = SocketModeHandler(app, SLACK_APP_TOKEN)
            handler.start()
        except KeyboardInterrupt:
            print("\n  Bot stopped by user.")
            break
        except Exception as exc:
            wait = min(30, 5 * attempt)   # back-off: 5s, 10s, 15s ... max 30s
            print(f"  Connection error: {exc}")
            print(f"  Reconnecting in {wait}s...")
            time.sleep(wait)


if __name__ == "__main__":
    _start_bot()
