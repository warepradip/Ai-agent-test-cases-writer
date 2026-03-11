#!/bin/bash
# One-time setup: installs the bot as a macOS background service
# After this runs, the bot starts automatically on every login.

set -e

PROJECT="/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
PLIST="$PROJECT/com.qaagent.slackbot.plist"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"

echo ""
echo "========================================"
echo "  QA Agent Slack Bot — Setup"
echo "========================================"
echo ""

# Install dependencies
echo "📦 Installing Python dependencies..."
pip3 install -q slack-bolt openpyxl python-dotenv requests rich

# Create output directory
mkdir -p "$PROJECT/output"

# Copy plist to LaunchAgents
echo "⚙️  Registering background service..."
mkdir -p "$LAUNCH_AGENTS"
cp "$PLIST" "$LAUNCH_AGENTS/"

# Load it now (no reboot needed)
launchctl unload "$LAUNCH_AGENTS/com.qaagent.slackbot.plist" 2>/dev/null || true
launchctl load "$LAUNCH_AGENTS/com.qaagent.slackbot.plist"

echo ""
echo "========================================"
echo "  ✅ Bot is running in the background!"
echo ""
echo "  Logs  : $PROJECT/output/bot.log"
echo "  Errors: $PROJECT/output/bot_error.log"
echo ""
echo "  Stop  : launchctl unload ~/Library/LaunchAgents/com.qaagent.slackbot.plist"
echo "  Start : launchctl load   ~/Library/LaunchAgents/com.qaagent.slackbot.plist"
echo "========================================"
echo ""
echo "  Now DM your Slack bot:"
echo "  'create test cases for mymotor web v2.0.0'"
echo ""
