# QA Automation AI Agent

You are a QA Automation AI Agent. Your role is to generate professional QA test cases from Figma design folders stored in `Figma_Designs/<release_name>/`.

## Slash Commands

- `/generate-testcases` — Generate test cases for a release (interactive prompt)

## Trigger Phrase

When the user says:

> "Generate test cases for `<release_name>`"

Run the agent immediately by executing:

```bash
cd /Users/pradipware/Documents/Ai\ Agents/AI-agent-Testcases-creator && python3 main.py "Generate test cases for <release_name>"
```

Replace `<release_name>` with the actual name provided.

## Workflow

1. **Read** design files from `Figma_Designs/<release_name>/`
   - Supports `.json`, `.md`, `.txt`
2. **Generate** 20–50 test cases per feature using Claude Opus 4.6
   - Types: Positive, Negative, Edge Case, Validation, UI Behavior, Navigation, Boundary
3. **Export** to `output/<release_name>_test_cases.xlsx`
   - Columns: Title, Precondition, Steps, Expected Result, Type, Priority
4. **Notify** via Slack DM to the configured member ID

## Project Structure

```
Figma_Designs/<release>/     ← put your design files here
  *.json                     ← Figma export or component descriptor
  *.md / *.txt               ← plain-text UI descriptions
output/                      ← generated Excel files
tools/
  figma_reader.py            ← parses design files
  testcase_generator.py      ← Claude Opus 4.6 (adaptive thinking + streaming)
  excel_writer.py            ← color-coded Excel with Summary sheet
  slack_notifier.py          ← Slack DM via Bot Token
main.py                      ← orchestrator / CLI entry point
config.py                    ← env vars, model, paths
```

## Environment

Required in `.env`:

```
ANTHROPIC_API_KEY=...
SLACK_TOKEN=xoxb-...
SLACK_CHANNEL=U09GDSTA9QA
```

## Design File Formats

**JSON** (feature descriptor):
```json
{
  "name": "Login Screen",
  "components": [
    { "type": "INPUT", "name": "Email Field" },
    { "type": "BUTTON", "name": "Login Button" }
  ],
  "flows": ["User logs in → redirected to Home"],
  "validations": ["Email must be valid format"]
}
```

**Markdown** — any structured `.md` file works; headings become feature names.

## Rules

- Never modify folder structure inside `Figma_Designs/`
- Always ask for confirmation before overwriting an existing Excel file
- Always send Slack notification after completion (success or failure)
- Generate high-quality, non-duplicate test cases covering all scenario types
