#!/bin/zsh
source ~/.zshrc 2>/dev/null || source ~/.zprofile 2>/dev/null
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "/Users/pradipware/Documents/Ai Agents/AI-agent-Testcases-creator"
exec /opt/homebrew/bin/python3 slack_bot.py
