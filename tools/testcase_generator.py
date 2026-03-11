"""
TestCaseGenerator — generates QA test cases via Claude.

Two modes (auto-detected):
  1. Claude Pro plan  — uses `claude -p` CLI (no API charges)
                        Active when ANTHROPIC_API_KEY is NOT set.
  2. Anthropic SDK    — uses the official SDK with your API key
                        Active when ANTHROPIC_API_KEY is set in .env.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console

console = Console()

MODEL        = "claude-opus-4-6"
VALID_TYPES  = {
    "Positive", "Negative", "Edge Case", "Validation", "UI", "Navigation", "Boundary",
    "Functional", "Regression", "Backend", "Security", "UX",
    # compound types from real test cases (kept as-is)
    "Functional / Regression", "Negative / Functional", "Edge / Regression",
    "Edge / Security", "UI / Functional", "Functional / Backend",
    "Backend / Functional", "UX / Negative",
}
VALID_PRIORITIES = {"High", "Medium", "Low"}

# ── Load real-world training examples (few-shot) ───────────────────────
def _load_training_examples() -> str:
    """
    Load curated real-world test cases from training_examples.json.
    Returns a formatted string of 4 diverse examples to include in the prompt.
    """
    examples_path = Path(__file__).parent / "training_examples.json"
    if not examples_path.exists():
        return ""
    try:
        with open(examples_path, "r") as f:
            examples = json.load(f)
        # Pick a diverse set: Functional, Negative, Edge, Regression
        picks = []
        desired_types = ["Functional", "Negative", "Edge", "Regression", "Backend", "UI"]
        for dtype in desired_types:
            for ex in examples:
                if dtype.lower() in ex.get("type", "").lower() and ex not in picks:
                    picks.append(ex)
                    break
            if len(picks) >= 4:
                break
        if not picks:
            picks = examples[:4]

        lines = ["Here are examples of the exact quality and format expected:\n"]
        for i, ex in enumerate(picks, 1):
            lines.append(f"EXAMPLE {i}:")
            lines.append(json.dumps({
                "title":           ex["title"],
                "precondition":    ex["precondition"],
                "steps":           ex["steps"],
                "expected_result": ex["expected_result"],
                "type":            ex["type"],
                "priority":        ex["priority"],
            }, indent=2))
            lines.append("")
        return "\n".join(lines)
    except Exception:
        return ""

_FEW_SHOT_EXAMPLES = _load_training_examples()

SYSTEM_PROMPT = """You are a Senior QA Engineer with 10+ years of experience in:
- Manual testing
- UI testing
- Functional testing
- Negative testing
- Edge case testing
- Boundary testing
- UX validation
- Navigation testing

Generate comprehensive, professional QA test cases from the UI design description provided.
These test cases will be used by QA teams in a professional software organisation.

Cover ALL of these scenario types:
- Positive       (happy path, expected successful flows)
- Negative       (invalid input, wrong credentials, forbidden states)
- Edge Case      (boundary values, empty data, maximum data)
- Validation     (field format rules, required fields, regex)
- UI             (button states, loading spinners, disabled states, toggles, modals)
- Navigation     (flow between screens, back navigation, deep links)
- Boundary       (min/max length, numeric limits, character limits)

Also cover:
- Empty fields and required-field enforcement
- Maximum and minimum length inputs
- Incorrect data formats (email, phone, date)
- Error messages — verify both presence and exact content
- Network failure states and retry behaviour
- Loading and skeleton states
- Button enable/disable conditions
- Session expiry and authentication edge cases

Generate 20–50 test cases per feature. Ensure maximum coverage without duplicate scenarios.

Return ONLY a valid JSON array — no markdown, no explanation, no code fences.

Each object must have exactly these keys:
{
  "title": "Clear, action-oriented test case title",
  "precondition": "System and user state required before executing this test",
  "steps": "Step 1: ...\\nStep 2: ...\\nStep 3: ...",
  "expected_result": "Precise expected system behaviour after the steps",
  "type": "Positive | Negative | Edge Case | Validation | UI | Navigation | Boundary",
  "priority": "High | Medium | Low"
}"""


class TestCaseGenerator:

    def __init__(self) -> None:
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if api_key:
            # SDK mode — uses paid API key
            try:
                import anthropic
                self._sdk_client = anthropic.Anthropic(api_key=api_key)
                self._mode = "sdk"
                console.print("  [dim]Generator mode: Anthropic SDK[/]")
            except ImportError:
                console.print(
                    "  [yellow]Warning:[/] anthropic package not installed. "
                    "Run: pip install anthropic\n  Falling back to claude CLI."
                )
                self._sdk_client = None
                self._mode = "cli"
        else:
            # CLI mode — uses Claude Pro plan, no API charges
            self._sdk_client = None
            self._mode = "cli"
            console.print("  [dim]Generator mode: Claude Pro CLI (no API charges)[/]")

    # ──────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────

    def generate(self, design_data: Dict[str, Any]) -> List[dict]:
        all_test_cases: List[dict] = []
        features     = design_data.get("features", [])
        release_name = design_data.get("release_name", "unknown")

        for idx, feature in enumerate(features, 1):
            feature_name = feature.get("name", f"Feature_{idx}")
            console.print(
                f"\n  [cyan]Generating:[/] [bold]{feature_name}[/] ({idx}/{len(features)})"
            )
            test_cases = self._generate_for_feature(release_name, feature)
            for tc in test_cases:
                tc["feature"] = feature_name
            all_test_cases.extend(test_cases)
            console.print(
                f"  [green]✓[/] {len(test_cases)} test case(s) for [bold]{feature_name}[/]"
            )

        return all_test_cases

    # ──────────────────────────────────────────────────────────────────
    # Internal
    # ──────────────────────────────────────────────────────────────────

    def _generate_for_feature(self, release_name: str, feature: dict) -> List[dict]:
        prompt = self._build_prompt(release_name, feature)
        try:
            if self._mode == "sdk":
                raw = self._call_sdk(prompt)
            else:
                raw = self._call_cli(prompt)
            return self._parse_response(raw, feature.get("name", "Unknown"))
        except Exception as exc:
            console.print(f"  [red]Error:[/] {exc}")
            return []

    # ── SDK path (paid API key) ────────────────────────────────────────

    def _call_sdk(self, prompt: str) -> str:
        import anthropic
        full_text = ""
        with self._sdk_client.messages.stream(          # type: ignore[union-attr]
            model=MODEL,
            max_tokens=8000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            for chunk in stream.text_stream:
                full_text += chunk
        return full_text.strip()

    # ── CLI path (Claude Pro plan) ─────────────────────────────────────

    def _call_cli(self, prompt: str) -> str:
        """
        Run `claude -p <prompt>` using the logged-in Claude Pro account.

        Key points:
          - CLAUDECODE / CLAUDE_CODE env vars are stripped so the CLI
            allows nested invocations from inside Claude Code sessions.
          - --dangerously-skip-permissions is NOT used (was the critical
            security issue — it bypasses safety checks and is unsupported).
        """
        full_prompt = f"{SYSTEM_PROMPT}\n\n---\n\n{prompt}"

        env = os.environ.copy()
        # Strip the guard that blocks nested Claude Code sessions
        env.pop("CLAUDECODE", None)
        env.pop("CLAUDE_CODE", None)

        result = subprocess.run(
            ["claude", "-p", full_prompt],   # no --dangerously-skip-permissions
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
        )

        if result.returncode != 0:
            err = (result.stderr.strip() or result.stdout.strip())[:500]
            raise RuntimeError(f"claude CLI error (exit {result.returncode}): {err}")

        return result.stdout.strip()

    # ──────────────────────────────────────────────────────────────────
    # Prompt builder
    # ──────────────────────────────────────────────────────────────────

    @staticmethod
    def _build_prompt(release_name: str, feature: dict) -> str:
        components = feature.get("components", [])
        comp_lines: List[str] = []
        for c in components[:40]:
            name  = c.get("name", "")
            ctype = c.get("type", "")
            text  = c.get("characters", "") or c.get("raw_description", "")
            line  = f"  - [{ctype}] {name}"
            if text:
                line += f': "{text[:100]}"'
            if c.get("state"):
                line += f"  ← {c['state']}"
            comp_lines.append(line)

        flows        = feature.get("flows", [])
        validations  = feature.get("validations", [])
        states       = feature.get("states", [])
        interactions = feature.get("interactions", [])
        raw_desc     = feature.get("raw_description", "")[:2000]

        states_block = (
            "\n--- Design States (from Figma layers) ---\n"
            + "\n".join(f"  - {s}" for s in states[:20])
            if states else ""
        )
        interactions_block = (
            "\n--- Prototype Interactions ---\n"
            + "\n".join(f"  - {i}" for i in interactions[:20])
            if interactions else ""
        )

        few_shot = f"\n{_FEW_SHOT_EXAMPLES}\n" if _FEW_SHOT_EXAMPLES else ""

        return f"""Release: {release_name}
Feature: {feature.get('name', 'Unknown')}
Type: {feature.get('type', 'screen')}
{few_shot}
--- UI Description ---
{raw_desc}

--- Components / Elements ---
{chr(10).join(comp_lines) or '(see description above)'}
{states_block}
{interactions_block}
--- User Flows ---
{chr(10).join(f'  - {f}' for f in flows[:15]) or '(infer from components)'}

--- Validation Rules ---
{chr(10).join(f'  - {v}' for v in validations[:15]) or '(infer common validations)'}

Generate 20-50 QA test cases as a JSON array only.
Match the quality, detail level, and writing style of the examples above.
Cover positive, negative, edge case, regression, UI, and backend scenarios for every state and interaction listed."""

    # ──────────────────────────────────────────────────────────────────
    # Response parser
    # ──────────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_response(text: str, feature_name: str) -> List[dict]:
        cleaned = re.sub(r"```(?:json)?\s*", "", text).strip()
        cleaned = re.sub(r"```\s*$", "", cleaned).strip()

        start = cleaned.find("[")
        end   = cleaned.rfind("]")
        if start == -1 or end == -1:
            console.print(f"  [yellow]Warning:[/] No JSON array found for '{feature_name}'")
            return []

        try:
            raw_cases = json.loads(cleaned[start: end + 1])
        except json.JSONDecodeError as exc:
            console.print(f"  [yellow]Warning:[/] JSON parse error for '{feature_name}': {exc}")
            return []

        test_cases = []
        for item in raw_cases:
            if not isinstance(item, dict):
                continue
            tc = {
                "title":           item.get("title", "Untitled").strip(),
                "precondition":    item.get("precondition", "").strip(),
                "steps":           item.get("steps", "").strip(),
                "expected_result": item.get("expected_result", item.get("result", "")).strip(),
                "type":            item.get("type", "Positive"),
                "priority":        item.get("priority", "Medium"),
            }
            # Accept compound types like "Functional / Backend" — only reject truly unknown ones
            if tc["type"] not in VALID_TYPES and "/" not in tc["type"]:
                tc["type"] = "Functional"
            if tc["priority"] not in VALID_PRIORITIES:
                tc["priority"] = "Medium"
            if len(tc["title"]) < 5 or len(tc["steps"]) < 10:
                continue
            test_cases.append(tc)

        return test_cases
