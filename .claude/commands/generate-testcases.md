# Generate Test Cases

Ask the user which release to process, then run the QA agent.

## Steps

1. Ask: "Which release do you want to generate test cases for? (e.g. `v2.1_login`, `sprint_15_checkout`)"
2. Wait for the user's answer
3. Run the agent:

```bash
cd /Users/pradipware/Documents/Ai\ Agents/AI-agent-Testcases-creator && python3 main.py "Generate test cases for $RELEASE_NAME"
```

4. Show the output and confirm where the Excel file was saved
5. Confirm Slack notification was sent to the configured member ID
