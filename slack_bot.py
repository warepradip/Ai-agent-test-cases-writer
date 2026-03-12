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
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

load_dotenv()

SLACK_BOT_TOKEN = os.getenv("SLACK_TOKEN")
SLACK_APP_TOKEN = os.getenv("SLACK_APP_TOKEN")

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
        user  = payload.get("user") or payload.get("event", {}).get("user", "?")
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

To generate test cases I need access to your Figma design.

Please provide one of the following:

1️⃣ *Figma Design Link*
   Example: `https://www.figma.com/design/ABC123/My-App`

2️⃣ *Figma API Key*
   Figma → Account Settings → Personal Access Tokens
   _(I'll then let you browse your projects and pick a file)_"""

HELP_TEXT = """\
*QA Automation Agent* 🤖

I generate professional QA test cases directly from Figma designs.

Just say:
• `generate test cases`
• `create test cases for the login screen`

I'll guide you step by step."""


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
    if event.get("bot_id") or event.get("subtype"):
        return

    user         = event.get("user")
    channel      = event.get("channel")
    channel_type = event.get("channel_type")
    text         = event.get("text", "").strip()
    msg_ts       = event.get("ts")

    if not user or not channel or not text:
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
        _update_session(user, channel, {"state": WAITING_TEAM_ID, "api_key": api_key})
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
            say(f"✅ *Figma file detected!* {key_note}\n• File key: `{file_key}`{node_hint}\n\n_Fetching pages..._")
            # Run in background so the event handler returns immediately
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

    # ── Case 2: PAT typed directly in chat ────────────────────────────
    # Detect figd_... or long alphanumeric token pasted in message text
    session = _get_session(user, channel)
    stripped = text.strip()
    if API_KEY_RE.match(stripped) and session.get("pending_file_key"):
        _process_figma_pat(client, say, user, channel, stripped, thread_ts, session)
        return

    # ── Case 3: Figma API key via secure button (FIX #3) ──────────────
    # Keys must no longer be sent as plain text in Slack messages.
    # If the user has a Figma URL already pending, show them the button.
    if session.get("pending_file_key"):
        _send_api_key_button(client, channel, user, thread_ts)
        return

    # ── Case 3: User wants to browse their Figma projects ─────────────
    # They need a Team ID flow — start with the secure key modal.
    _update_session(user, channel, {"browse_mode": True})
    _send_api_key_button(client, channel, user, thread_ts)
    return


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
        if "429" in err_str or "rate limit" in err_str.lower():
            say(
                f"⚠️ *Figma API limit reached for today.*\n\n"
                f"Too many requests were made to Figma today, so your API token's daily quota is exhausted.\n\n"
                f"*You have two options:*\n\n"
                f"*Option 1 — Try again tomorrow* _(limit resets daily)_\n"
                f"Your token quota will automatically reset. Just try again tomorrow.\n\n"
                f"*Option 2 — Generate a new Figma token now* _(takes 60 seconds)_\n"
                f"1. Open <https://www.figma.com|figma.com> → click your profile picture → *Settings*\n"
                f"2. Scroll to *Personal Access Tokens* → click *Generate new token*\n"
                f"3. Give it any name (e.g. `QA Agent 2`) → copy the `figd_...` token\n"
                f"4. Paste the new token here in chat — I'll save it automatically ✅"
            )
        elif "timed out" in err_str.lower() or "timeout" in err_str.lower() or "20s" in err_str:
            say(f"⏳ *Figma is taking too long to respond.*\n\nThe file may be very large. Please wait a moment and try again.")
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


def _ask_page_selection(
    say, user: str, channel: str, file_key: str, api_key: str
) -> bool:
    """
    Fetch the file's pages and show a numbered list to the user.
    Stores pages in session and sets state to WAITING_PAGE.
    Returns True if pages were found, False if only one page (auto-select).
    """
    log.info(f"PAGE_FETCH START  user={user}  file={file_key}")
    try:
        figma = FigmaAPIClient(api_key)
        pages = figma.get_file_pages(file_key)
        log.info(f"PAGE_FETCH OK  user={user}  pages={len(pages)}")
    except Exception as exc:
        log.error(f"PAGE_FETCH ERROR  user={user}  error={exc}")
        say(f"❌ Could not fetch file pages.\n\nError: `{exc}`")
        return False

    if not pages:
        return False

    if len(pages) == 1:
        # Only one page — auto-select, no need to ask
        _update_session(user, channel, {
            "state":          WAITING_RELEASE_NAME,
            "selected_page":  pages[0],
            "suggested_name": _sanitize_release_name(pages[0]["name"]),
        })
        return False

    _update_session(user, channel, {"state": WAITING_PAGE, "pages": pages})

    lines = [
        "📄 *This file has multiple pages (releases):*\n\n"
        "Which page do you want to generate test cases for?\n"
        "Reply with the *number*:\n"
    ]
    for idx, page in enumerate(pages, 1):
        lines.append(f"*{idx}.* {page['name']}")
    say("\n".join(lines))
    return True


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
    """User replied with their preferred release name after sharing a Figma URL."""
    session = _get_session(user, channel)

    # Accept "ok" / "yes" / empty → use the suggested name
    raw = text.strip()
    if raw.lower() in ("ok", "yes", "y", "sure", "use it", "fine", ""):
        release_name = session.get("suggested_name", "figma_release")
    else:
        # Sanitize whatever the user typed
        import re as _re
        release_name = _re.sub(r"[^\w\s\-]", "", raw)
        release_name = _re.sub(r"\s+", "_", release_name.strip())[:60]
        if not release_name:
            say("❓ That doesn't look like a valid release name. Please try again (e.g. `v2.1_login`).")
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
        target=_run_pipeline,
        args=(client, channel, user, file_key, release_name, api_key, thread_ts, node_id),
        daemon=True,
    ).start()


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
        if "429" in err_str or "rate limit" in err_str.lower():
            update_status(
                f"⏳ *Figma API rate limit hit.*\n\n"
                f"Too many requests in a short time. "
                f"Please wait *30–60 seconds* and try again.\n\n"
                f"_Tip: Avoid triggering generation multiple times quickly._"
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

    update_status(
        f"✅ *Design analysed:* _{file_name}_\n"
        f"• Screens: *{len(features)}*\n"
        f"• States detected: *{state_count}* (error, disabled, loading, …)\n"
        f"• Prototype interactions: *{iact_count}*\n\n"
        f"🤖 *Generating test cases...*\n"
        f"☕ _Grab a tea and chill — I'll drop the Excel file here when done._"
    )

    # ── Step 3: Generate test cases ───────────────────────────────
    try:
        test_cases = TestCaseGenerator().generate(design_data)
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
    claude_cli       = shutil.which("claude")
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
