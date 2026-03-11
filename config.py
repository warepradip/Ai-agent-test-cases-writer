import os
from dotenv import load_dotenv

load_dotenv()

# Slack
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL")
SLACK_TOKEN       = os.getenv("SLACK_TOKEN")
SLACK_CHANNEL     = os.getenv("SLACK_CHANNEL", "")

# Figma REST API key (optional — used when fetching designs via URL in slack_bot.py)
FIGMA_API_KEY = os.getenv("FIGMA_API_KEY", "")

# Paths
FIGMA_DESIGNS_DIR = "Figma_Designs"
OUTPUT_DIR        = "output"

# Excel / XML columns
COLUMNS = ["Title", "Precondition", "Steps", "Expected Result", "Type", "Priority"]
EXCEL_COLUMNS = COLUMNS  # backwards compat
