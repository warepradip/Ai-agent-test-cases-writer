# Analyze Figma Design & Generate Test Cases

Deeply analyze a Figma design file (live URL or local export) and generate
comprehensive positive, negative, and edge case test cases.

## Steps

1. Ask the user:
   - "Please provide your **Figma file URL** (e.g. `https://www.figma.com/file/ABC123/MyApp`)
     OR a **local release name** from `Figma_Designs/<release>/`."
   - "What should this release be called? (used for the output file name, e.g. `v3_checkout`)"

2. Wait for the user's answers.

3. **If a Figma URL was provided**, run:

```bash
cd /Users/pradipware/Documents/Ai\ Agents/AI-agent-Testcases-creator && \
  python3 main.py --figma-url "$FIGMA_URL" --release-name "$RELEASE_NAME"
```

   This will:
   - Fetch the live Figma file via the REST API
   - Run `FigmaAnalyzer` to extract:
     - Full component tree for every screen/frame
     - Design states (error, disabled, loading, empty, success, hover, etc.)
     - Prototype interaction / navigation links
     - Inferred validation rules
   - Feed the enriched context to the test case generator
   - Generate 20–50 test cases per screen covering **Positive, Negative, Edge Case,
     Validation, UI, Navigation, and Boundary** scenarios
   - Export to `output/<release_name>_test_cases.xlsx`
   - Send a Slack DM notification

4. **If a local release name was provided**, run:

```bash
cd /Users/pradipware/Documents/Ai\ Agents/AI-agent-Testcases-creator && \
  python3 main.py "Generate test cases for $RELEASE_NAME"
```

5. Show the full terminal output.

6. Confirm:
   - Path to the generated Excel file
   - Number of test cases generated per screen
   - States and interactions found in the design
   - Whether the Slack notification was sent

## What FigmaAnalyzer extracts

| Extraction | Description |
|---|---|
| **Screens** | Every top-level frame on every Figma page |
| **Components** | Full recursive component tree (up to depth 8) with text content |
| **Design States** | Layers named with: error, disabled, loading, empty, success, hover, pressed, focus, skeleton, placeholder, warning … |
| **Prototype Links** | On-click / on-hover navigation between frames, overlay opens, URL opens |
| **Validation Rules** | Inferred from component names: email, password, phone, OTP, date, card, amount … |
| **User Flows** | Derived from prototype interactions + component patterns (buttons, inputs, nav bars, modals, search, cards) |

## Test case types generated

- **Positive** — happy path, successful flows
- **Negative** — invalid input, forbidden states, wrong credentials
- **Edge Case** — boundary values, empty data, maximum length, special characters
- **Validation** — field format rules, required fields, regex enforcement
- **UI** — button states, loading spinners, disabled states, toggles, modals, error banners
- **Navigation** — screen transitions, back navigation, deep links, prototype flows
- **Boundary** — min/max length, numeric limits, character limits

## Requirements

- `FIGMA_API_KEY` set in `.env` (for live URL mode)
- `ANTHROPIC_API_KEY` set in `.env`
- `SLACK_TOKEN` + `SLACK_CHANNEL` set in `.env` (optional — skipped if missing)
