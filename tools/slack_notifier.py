"""
SlackNotifier — sends DM or channel notifications via:
  - Slack Bot Token + Member ID  (preferred, sends to your personal DM)
  - Incoming Webhook URL         (fallback, sends to a channel)

Priority: Bot Token > Webhook URL
"""

import json
from datetime import datetime

import requests
from config import SLACK_WEBHOOK_URL, SLACK_TOKEN, SLACK_CHANNEL
from rich.console import Console

console = Console()

SLACK_POST_MESSAGE_URL = "https://slack.com/api/chat.postMessage"


class SlackNotifier:
    def __init__(self):
        self.token = SLACK_TOKEN          # Bot token: xoxb-...
        self.channel = SLACK_CHANNEL      # Member ID (U09GDSTA9QA) or #channel-name
        self.webhook_url = SLACK_WEBHOOK_URL

        if self.token and self.channel:
            self.mode = "bot"
            console.print(
                f"  [dim]Slack mode: Bot Token → DM to [bold]{self.channel}[/][/]"
            )
        elif self.webhook_url:
            self.mode = "webhook"
            console.print("  [dim]Slack mode: Incoming Webhook[/]")
        else:
            self.mode = None
            console.print(
                "  [yellow]⚠[/] No Slack credentials set — notifications disabled.\n"
                "  Set SLACK_TOKEN + SLACK_CHANNEL in .env to receive personal DMs."
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def notify_success(
        self,
        release_name: str,
        feature_count: int,
        total_test_cases: int,
        excel_file: str,
    ) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        message = (
            f"✅ *Test Case Generation Completed*\n\n"
            f"• *Release:* `{release_name}`\n"
            f"• *Features Processed:* {feature_count}\n"
            f"• *Total Test Cases Generated:* {total_test_cases}\n"
            f"• *Excel File:* `{excel_file}`\n"
            f"• *Generated At:* {timestamp}"
        )
        self._send(message, color="#36a64f")

    def notify_failure(self, release_name: str, error_message: str) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        message = (
            f"❌ *Test Case Generation Failed*\n\n"
            f"• *Release:* `{release_name}`\n"
            f"• *Error:* {error_message}\n"
            f"• *Timestamp:* {timestamp}"
        )
        self._send(message, color="#FF0000")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _send(self, text: str, color: str = "#36a64f") -> None:
        if self.mode == "bot":
            self._send_via_bot(text, color)
        elif self.mode == "webhook":
            self._send_via_webhook(text, color)
        else:
            console.print("  [dim]Slack notification skipped (no credentials).[/]")

    def _send_via_bot(self, text: str, color: str) -> None:
        """Send a DM using Bot Token + Member ID (chat.postMessage)."""
        payload = {
            "channel": self.channel,   # Member ID like U09GDSTA9QA → opens a DM
            "attachments": [
                {
                    "color": color,
                    "text": text,
                    "mrkdwn_in": ["text"],
                }
            ],
        }
        try:
            response = requests.post(
                SLACK_POST_MESSAGE_URL,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.token}",
                },
                timeout=10,
            )
            data = response.json()
            if data.get("ok"):
                console.print("  [green]✓[/] Slack DM sent successfully.")
            else:
                error = data.get("error", "unknown_error")
                console.print(f"  [yellow]⚠[/] Slack API error: {error}")
                if error == "not_in_channel":
                    console.print(
                        "  [dim]Tip: Make sure your bot is added to the workspace "
                        "and has 'chat:write' scope.[/]"
                    )
        except requests.RequestException as exc:
            console.print(f"  [yellow]⚠[/] Slack DM failed: {exc}")

    def _send_via_webhook(self, text: str, color: str) -> None:
        """Send via Incoming Webhook (channel only, no DMs)."""
        payload = {
            "attachments": [
                {
                    "color": color,
                    "text": text,
                    "mrkdwn_in": ["text"],
                }
            ]
        }
        try:
            response = requests.post(
                self.webhook_url,
                data=json.dumps(payload),
                headers={"Content-Type": "application/json"},
                timeout=10,
            )
            if response.status_code == 200:
                console.print("  [green]✓[/] Slack notification sent.")
            else:
                console.print(
                    f"  [yellow]⚠[/] Slack returned {response.status_code}: {response.text}"
                )
        except requests.RequestException as exc:
            console.print(f"  [yellow]⚠[/] Slack notification failed: {exc}")
