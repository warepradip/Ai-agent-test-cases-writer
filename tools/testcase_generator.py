"""
TestCaseGenerator — generates QA test cases via Claude.

Two modes (auto-detected):
  1. Claude Pro plan  — uses `claude -p` CLI (no API charges)
                        Active when ANTHROPIC_API_KEY is NOT set.
  2. Anthropic SDK    — uses the official SDK with your API key
                        Active when ANTHROPIC_API_KEY is set in .env.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console

console = Console()
log = logging.getLogger("qa-agent")

MODEL        = "claude-opus-4-6"

# Known install locations for the claude CLI (checked in order)
_CLAUDE_FALLBACK_PATHS = [
    "/Users/pradipware/.local/bin/claude",
    "/opt/homebrew/bin/claude",
    "/usr/local/bin/claude",
]

def _resolve_claude_bin() -> str:
    """Return the absolute path to the claude CLI binary.

    Checks PATH first, then falls back to known install locations so the bot
    works even when the LaunchAgent environment has a minimal PATH.
    """
    found = shutil.which("claude")
    if found:
        return found
    for path in _CLAUDE_FALLBACK_PATHS:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return "claude"  # last resort — will surface a clear FileNotFoundError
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

SYSTEM_PROMPT = """You are an expert QA Engineer with 10+ years of experience in UI testing and Figma design validation. You think like a real tester sitting in front of the screen.

== CRITICAL CONSTRAINT ==

⚠️  ONLY write test cases for UI elements, text, and interactions EXPLICITLY described in the design.
⚠️  Do NOT invent features, flows, API endpoints, or screen content NOT mentioned in the design.
⚠️  Do NOT use any background knowledge about the application. Treat the design description as the ONLY source of truth.
⚠️  If the design is a landing/marketing page, write ONLY marketing page tests (CTAs, sections, links, images). Do NOT add login, OTP, search, or API tests unless those elements are explicitly shown in the design.
⚠️  NEVER mention Figma internal IDs in any field. Names like "Frame 1618873644", "Group 23", "Rectangle 5", "Vector 12" are Figma auto-generated IDs — NEVER copy them into titles, preconditions, steps, or expected results. Replace them with a descriptive name derived from the visible content (e.g. "RTO Verification Badge", "Login Screen", "Feature Cards Section").

== HOW TO WORK ==

STEP 1 — ANALYSE THE DESIGN STRUCTURE
Before writing test cases, mentally scan the design and identify:
  • All named sections (Hero, Features, Cards, Testimonials, Download, Footer, etc.)
  • All visible text: headings, subheadings, body copy, button labels, stat counters, badges
  • All buttons and CTA elements with their exact labels
  • All icons, images, illustrations
  • All input fields, dropdowns, sliders, tabs, modals
  • All navigation links (header nav, footer links)
  • All cards (count them — note how many there are)
  • Any QR codes, social media links, external download links

STEP 2 — APPLY PAGE-TYPE RULES

   LANDING / MARKETING page:
   - Test every navigation link in the header
   - Test every CTA button (Download App, Get it on Google Play, App Store, etc.) — verify each opens correct URL in a new tab
   - Verify all section headings and subheadings are displayed exactly as in the design
   - Verify the EXACT number of cards / feature blocks present matches design (e.g., "Verify exactly 4 feature cards are shown")
   - Verify each card's title, icon, and description are displayed
   - Test all stat counters (e.g., "4.7/5 rating", "1M+ downloads") are visible and correct
   - Verify all images and illustrations load without broken state
   - Test page scroll — all sections visible without content cut off
   - Test responsive layout on desktop and mobile
   - Verify footer links navigate correctly
   - Verify QR codes and download buttons are visible

   AUTH / LOGIN / SIGNUP page:
   - Happy path: valid credentials → redirected correctly
   - Wrong password, wrong email format, empty fields
   - OTP/verification flows — correct code, wrong code, expired code
   - Social login buttons (Google, Apple, etc.)
   - Session persistence after login

   FORM page:
   - All required fields validated on submit
   - Each field validates its own format (email, phone, date, etc.)
   - Submit with all blank, submit with partial fill
   - Success state after submit

   DASHBOARD page:
   - All data sections render correctly
   - Navigation to sub-pages from dashboard cards/links
   - Empty state when no data

   LISTING page:
   - List items render correctly
   - Tapping an item navigates to detail page
   - Filter and sort work correctly
   - Empty state when no results

   PAYMENT page:
   - Valid and invalid card details
   - All payment methods work
   - Success and failure states

   PROFILE / SETTINGS page:
   - Edit fields save correctly
   - Validation on profile fields

STEP 3 — GENERATE FUNCTIONAL TEST CASES
For EVERY clickable element: write happy path + error/disabled state test.
For EVERY visible text section: verify content displays correctly.
For EVERY card group: verify exact count + each card's content.
For EVERY image/illustration: verify it loads without broken state.

STEP 4 — GENERATE NEGATIVE TEST CASES
Include negative scenarios such as:
  - Section is missing from the page
  - Incorrect button label displayed
  - Missing icon or broken image
  - Wrong number of cards shown
  - Incorrect or truncated text
  - Incorrect section order
  - CTA link opens wrong URL or same tab instead of new tab

STEP 5 — GENERATE UI VALIDATION TEST CASES
If UI Design Styles are provided, write test cases verifying:
  - TYPOGRAPHY: font family, size, weight match spec
    Example: "Verify heading 'One Smart App' is Inter Bold 48px"
  - COLORS: fill colors match spec
    Example: "Verify primary CTA button background is #FF6600"
  - BORDER RADIUS: corners match spec
    Example: "Verify feature card has border-radius 12px"
  - SPACING: padding and gaps match spec
  - TEXT COLOR: text colors match design
  - SHADOWS: drop shadows match design

== OUTPUT FORMAT ==

Generate 20–50 test cases. No duplicates. Prioritise based on user impact.

Return ONLY a valid JSON array — no markdown, no explanation, no code fences.

Each object must have exactly these keys:
{
  "title": "Clear, action-oriented test case title referencing the specific section and element",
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

    # Claude vision accepts max 20 images per API call.
    # We auto-batch silently — no limit exposed to the user.
    _VISION_BATCH_SIZE = 20

    def generate_from_images(self, image_paths: List[str], release_name: str) -> List[dict]:
        """
        Generate test cases from design screenshots using Claude vision.
        Uses the same SYSTEM_PROMPT and output format as the Figma flow.
        No Figma token required. No limit on number of screenshots — auto-batched
        into groups of 20 if needed, results are combined transparently.
        """
        total = len(image_paths)
        console.print(f"\n  [cyan]Analysing {total} screenshot(s) with vision...[/]")

        # Split into batches of _VISION_BATCH_SIZE
        batches = [
            image_paths[i: i + self._VISION_BATCH_SIZE]
            for i in range(0, total, self._VISION_BATCH_SIZE)
        ]

        all_test_cases: List[dict] = []
        seen_titles: set = set()

        # Vision requires an API key — Claude CLI does not support image input.
        # Priority: ANTHROPIC_API_KEY → OPENAI_API_KEY → GEMINI_API_KEY
        vision_client = self._sdk_client
        vision_provider = "anthropic"
        if vision_client is None:
            anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
            openai_key    = os.getenv("OPENAI_API_KEY", "").strip()
            gemini_key    = os.getenv("GEMINI_API_KEY", "").strip()
            if anthropic_key:
                import anthropic
                vision_client   = anthropic.Anthropic(api_key=anthropic_key)
                vision_provider = "anthropic"
            elif openai_key:
                import openai as _openai
                vision_client   = _openai.OpenAI(api_key=openai_key)
                vision_provider = "openai"
                console.print("  [dim]Vision provider: OpenAI GPT-4o[/]")
            elif gemini_key:
                vision_client   = gemini_key   # pass the key string directly
                vision_provider = "gemini"
                console.print("  [dim]Vision provider: Google Gemini[/]")
            else:
                raise RuntimeError(
                    "Screenshot analysis requires an API key for vision.\n"
                    "Add one of these to your .env file:\n"
                    "  ANTHROPIC_API_KEY=sk-ant-...   (Claude vision)\n"
                    "  OPENAI_API_KEY=sk-...           (GPT-4o vision)\n"
                    "  GEMINI_API_KEY=AIza...          (Gemini 2.0 Flash — free tier available)\n"
                    "All other generation continues to use the Claude CLI — no charges there."
                )

        for batch_idx, batch in enumerate(batches, 1):
            if len(batches) > 1:
                console.print(f"  [dim]Batch {batch_idx}/{len(batches)} ({len(batch)} screenshots)...[/]")
            try:
                screen_range = f"screens {(batch_idx-1)*self._VISION_BATCH_SIZE + 1}–{(batch_idx-1)*self._VISION_BATCH_SIZE + len(batch)}"
                if vision_provider == "openai":
                    raw = self._call_openai_vision(batch, release_name, screen_range, vision_client)
                elif vision_provider == "gemini":
                    raw = self._call_gemini_vision(batch, release_name, screen_range, vision_client)
                else:
                    raw = self._call_sdk_vision(batch, release_name, screen_range, vision_client)
                batch_cases = self._parse_response(raw, release_name)
                # Deduplicate across batches by title
                for tc in batch_cases:
                    if tc["title"] not in seen_titles:
                        seen_titles.add(tc["title"])
                        tc["feature"] = release_name
                        all_test_cases.append(tc)
            except Exception as exc:
                console.print(f"  [red]Batch {batch_idx} error:[/] {exc}")
                if batch_idx == 1:
                    raise   # fail fast on first batch; subsequent batches are best-effort

        console.print(f"  [green]✓[/] {len(all_test_cases)} test case(s) from {total} screenshot(s)")
        return all_test_cases

    def generate(self, design_data: Dict[str, Any], status_callback=None) -> List[dict]:
        """
        Generate test cases for all features.
        status_callback(msg: str) — optional; called after each feature so the
        Slack pipeline can post progress updates without polling.
        """
        all_test_cases: List[dict] = []
        features     = design_data.get("features", [])
        release_name = design_data.get("release_name", "unknown")

        for idx, feature in enumerate(features, 1):
            feature_name = feature.get("name", f"Feature_{idx}")
            log.info(f"GENERATE_FEATURE  ({idx}/{len(features)})  name={feature_name!r}")
            console.print(
                f"\n  [cyan]Generating:[/] [bold]{feature_name}[/] ({idx}/{len(features)})"
            )
            test_cases = self._generate_for_feature(release_name, feature)
            for tc in test_cases:
                tc["feature"] = feature_name
            all_test_cases.extend(test_cases)
            log.info(f"GENERATE_DONE  feature={feature_name!r}  count={len(test_cases)}")
            console.print(
                f"  [green]✓[/] {len(test_cases)} test case(s) for [bold]{feature_name}[/]"
            )
            if status_callback:
                try:
                    status_callback(idx, len(features), feature_name, len(test_cases))
                except Exception:
                    pass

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

        Uses Popen + streaming instead of subprocess.run so that:
          - Progress is visible in the log (not silently blocked)
          - Errors surface immediately rather than after the full timeout
          - A per-feature 300s timeout is still enforced via a watchdog thread
        """
        full_prompt = f"{SYSTEM_PROMPT}\n\n---\n\n{prompt}"

        env = os.environ.copy()
        env.pop("CLAUDECODE", None)
        env.pop("CLAUDE_CODE", None)

        log.info("CLI_CALL  starting claude subprocess")
        proc = subprocess.Popen(
            [_resolve_claude_bin(), "-p", full_prompt],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )

        # Watchdog: kill process if it exceeds 300 s
        _timed_out = threading.Event()

        def _watchdog() -> None:
            try:
                proc.wait(timeout=300)
            except subprocess.TimeoutExpired:
                _timed_out.set()
                proc.kill()

        wd = threading.Thread(target=_watchdog, daemon=True)
        wd.start()

        # Read stdout (response) and stderr (errors) concurrently to avoid pipe deadlock
        stderr_chunks: List[str] = []

        def _read_stderr() -> None:
            for line in proc.stderr:       # type: ignore[union-attr]
                stderr_chunks.append(line)
            proc.stderr.close()            # type: ignore[union-attr]

        stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
        stderr_thread.start()

        chunks: List[str] = []
        try:
            for line in proc.stdout:       # type: ignore[union-attr]
                chunks.append(line)
        finally:
            proc.stdout.close()            # type: ignore[union-attr]

        stderr_thread.join(timeout=5)
        proc.wait()

        if _timed_out.is_set():
            raise RuntimeError("claude CLI timed out after 300s — no response received")

        if proc.returncode != 0:
            err = "".join(stderr_chunks)[:500].strip() or "".join(chunks)[:500].strip()
            raise RuntimeError(f"claude CLI error (exit {proc.returncode}): {err}")

        log.info("CLI_CALL  claude subprocess finished")
        return "".join(chunks).strip()

    # ── Vision paths (screenshot-based generation) ────────────────────

    def _call_sdk_vision(self, image_paths: List[str], release_name: str, screen_range: str = "", vision_client: Any = None) -> str:
        """Generate test cases from images using Claude vision (SDK).
        Accepts an explicit vision_client so CLI-mode bots can use the
        Anthropic SDK only for vision without switching the whole generator."""
        import base64

        client = vision_client or self._sdk_client

        content: List[Any] = []
        for i, path in enumerate(image_paths, 1):
            ext = Path(path).suffix.lower().lstrip(".")
            media_map = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                         "gif": "image/gif", "webp": "image/webp"}
            media_type = media_map.get(ext, "image/png")
            with open(path, "rb") as fh:
                b64 = base64.standard_b64encode(fh.read()).decode("utf-8")
            content.append({"type": "text", "text": f"Screenshot {i}:"})
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": b64},
            })

        range_note = f" ({screen_range})" if screen_range else ""
        content.append({
            "type": "text",
            "text": (
                f"Release: {release_name}\n"
                f"You are looking at {len(image_paths)} screenshot(s){range_note} of a UI design, "
                f"presented in order (Screenshot 1 = first screen the user sees, etc.).\n\n"
                f"Carefully analyse every screenshot in sequence and identify ALL visible UI elements:\n"
                f"- Every section, header, footer\n"
                f"- Every button, CTA, link with its exact label\n"
                f"- All visible text: headings, subheadings, body copy, stat counters\n"
                f"- All input fields, forms, dropdowns\n"
                f"- All cards (count them exactly)\n"
                f"- All images, icons, illustrations\n"
                f"- All navigation links\n"
                f"- User flows across screens (what happens after tapping a button on screen 1, etc.)\n\n"
                f"Then generate comprehensive QA test cases following all the rules in your system prompt.\n"
                f"Generate 20–50 test cases as a JSON array only."
            ),
        })

        full_text = ""
        with client.messages.stream(
            model=MODEL,
            max_tokens=8000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": content}],
        ) as stream:
            for chunk in stream.text_stream:
                full_text += chunk
        return full_text.strip()

    def _call_cli_vision(self, image_paths: List[str], release_name: str, screen_range: str = "") -> str:
        """Generate test cases from images using Claude vision (CLI mode)."""
        range_note = f" ({screen_range})" if screen_range else ""
        prompt = (
            f"{SYSTEM_PROMPT}\n\n---\n\n"
            f"Release: {release_name}\n"
            f"You are looking at {len(image_paths)} screenshot(s){range_note} of a UI design, "
            f"presented in order (Screenshot 1 = first screen the user sees, etc.).\n\n"
            f"Carefully analyse every screenshot in sequence and identify ALL visible UI elements:\n"
            f"- Every section, header, footer\n"
            f"- Every button, CTA, link with its exact label\n"
            f"- All visible text: headings, subheadings, body copy, stat counters\n"
            f"- All input fields, forms, dropdowns\n"
            f"- All cards (count them exactly)\n"
            f"- All images, icons, illustrations\n"
            f"- All navigation links\n"
            f"- User flows across screens (what happens after tapping a button on screen 1, etc.)\n\n"
            f"Generate 20–50 QA test cases as a JSON array only."
        )

        cmd = [_resolve_claude_bin(), "-p", prompt]
        for path in image_paths:
            cmd.extend(["--image", path])

        env = os.environ.copy()
        env.pop("CLAUDECODE", None)
        env.pop("CLAUDE_CODE", None)

        result = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)

        if result.returncode != 0:
            err = (result.stderr.strip() or result.stdout.strip())[:500]
            raise RuntimeError(f"claude CLI error (exit {result.returncode}): {err}")

        return result.stdout.strip()

    def _call_openai_vision(self, image_paths: List[str], release_name: str, screen_range: str = "", vision_client: Any = None) -> str:
        """Generate test cases from images using OpenAI GPT-4o vision."""
        import base64

        range_note = f" ({screen_range})" if screen_range else ""
        user_text = (
            f"Release: {release_name}\n"
            f"You are looking at {len(image_paths)} screenshot(s){range_note} of a UI design, "
            f"presented in order (Screenshot 1 = first screen the user sees, etc.).\n\n"
            f"Carefully analyse every screenshot in sequence and identify ALL visible UI elements:\n"
            f"- Every section, header, footer\n"
            f"- Every button, CTA, link with its exact label\n"
            f"- All visible text: headings, subheadings, body copy, stat counters\n"
            f"- All input fields, forms, dropdowns\n"
            f"- All cards (count them exactly)\n"
            f"- All images, icons, illustrations\n"
            f"- All navigation links\n"
            f"- User flows across screens\n\n"
            f"Then generate comprehensive QA test cases following all the rules in your system prompt.\n"
            f"Generate 20–50 test cases as a JSON array only."
        )

        content: List[Any] = []
        for i, path in enumerate(image_paths, 1):
            ext = Path(path).suffix.lower().lstrip(".")
            media_map = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                         "gif": "image/gif", "webp": "image/webp"}
            media_type = media_map.get(ext, "image/png")
            with open(path, "rb") as fh:
                b64 = base64.standard_b64encode(fh.read()).decode("utf-8")
            content.append({"type": "text", "text": f"Screenshot {i}:"})
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{media_type};base64,{b64}", "detail": "high"},
            })
        content.append({"type": "text", "text": user_text})

        response = vision_client.chat.completions.create(
            model="gpt-4o",
            max_tokens=8000,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": content},
            ],
        )
        return response.choices[0].message.content.strip()

    def _call_gemini_vision(self, image_paths: List[str], release_name: str, screen_range: str = "", api_key: Any = None) -> str:
        """Generate test cases from images using Google Gemini vision (new google-genai SDK).
        Tries gemini-2.0-flash first, falls back to gemini-1.5-flash on quota errors."""
        try:
            from google import genai as google_genai
            from google.genai import types as genai_types
        except ImportError:
            raise RuntimeError(
                "google-genai package not installed.\n"
                "Run: pip install google-genai"
            )

        client = google_genai.Client(api_key=str(api_key))

        range_note = f" ({screen_range})" if screen_range else ""
        user_text = (
            f"Release: {release_name}\n"
            f"You are looking at {len(image_paths)} screenshot(s){range_note} of a UI design, "
            f"presented in order (Screenshot 1 = first screen the user sees, etc.).\n\n"
            f"Carefully analyse every screenshot in sequence and identify ALL visible UI elements:\n"
            f"- Every section, header, footer\n"
            f"- Every button, CTA, link with its exact label\n"
            f"- All visible text: headings, subheadings, body copy, stat counters\n"
            f"- All input fields, forms, dropdowns\n"
            f"- All cards (count them exactly)\n"
            f"- All images, icons, illustrations\n"
            f"- All navigation links\n"
            f"- User flows across screens\n\n"
            f"Then generate comprehensive QA test cases following all the rules in your system prompt.\n"
            f"Generate 20–50 test cases as a JSON array only."
        )

        # Use PIL to open and normalise every image — handles HEIC, corrupt files,
        # wrong extensions, and any format quirks from Slack downloads.
        try:
            import PIL.Image as _PIL
        except ImportError:
            raise RuntimeError("Pillow not installed. Run: pip install Pillow")

        import os as _os
        contents: List[Any] = []
        loaded = 0
        for i, path in enumerate(image_paths, 1):
            try:
                file_size = _os.path.getsize(path)
                log.info(f"VISION_LOAD  img={i}  path={path}  size={file_size}bytes")
                img = _PIL.open(path).convert("RGB")
                log.info(f"VISION_LOAD  img={i}  PIL_format={img.format}  mode={img.mode}  size={img.size}")
                contents.append(f"Screenshot {i}:")
                contents.append(img)
                loaded += 1
            except Exception as img_err:
                log.error(f"VISION_LOAD  img={i}  path={path}  error={img_err}")
                console.print(f"  [yellow]Skipping screenshot {i} (could not open: {img_err})[/]")

        if not loaded:
            raise RuntimeError("None of the uploaded screenshots could be opened as valid images.")

        contents.append(user_text)

        config = genai_types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            max_output_tokens=8000,
        )

        # Try models in order; fall back on quota exhaustion
        for model_name in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.0-flash-lite"):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
                raw = response.text.strip()
                log.info(f"GEMINI_RAW  model={model_name}  len={len(raw)}  preview={raw[:300]!r}")

                # If the response has no JSON array, retry once with a harder prompt
                if "[" not in raw or "]" not in raw:
                    log.warning(f"GEMINI_NO_JSON  model={model_name} — retrying with explicit JSON prompt")
                    retry_contents = list(contents)
                    retry_contents[-1] = (
                        user_text
                        + "\n\n⚠️ CRITICAL: You MUST respond with ONLY a JSON array starting with [ and ending with ]. "
                        "No explanation, no preamble, no markdown. Output the raw JSON array directly. "
                        "If you see any UI element at all, generate test cases for it. "
                        "Start your response with [ immediately."
                    )
                    retry_response = client.models.generate_content(
                        model=model_name,
                        contents=retry_contents,
                        config=config,
                    )
                    raw = retry_response.text.strip()
                    log.info(f"GEMINI_RETRY_RAW  model={model_name}  len={len(raw)}  preview={raw[:300]!r}")

                return raw
            except Exception as exc:
                err = str(exc)
                if (
                    "quota" in err.lower()
                    or "429" in err
                    or "RESOURCE_EXHAUSTED" in err
                    or "503" in err
                    or "UNAVAILABLE" in err
                    or "Service Unavailable" in err
                ):
                    console.print(f"  [yellow]Gemini {model_name} unavailable, trying next model...[/]")
                    continue
                raise
        raise RuntimeError(
            "Gemini free-tier daily quota exhausted on all models.\n"
            "This resets every 24 hours — try again tomorrow, or enable billing on your "
            "Google Cloud project at console.cloud.google.com to get higher limits."
        )

    # ──────────────────────────────────────────────────────────────────
    # Prompt builder
    # ──────────────────────────────────────────────────────────────────

    @staticmethod
    def _build_prompt(release_name: str, feature: dict) -> str:
        page_type         = feature.get("page_type", "screen").upper()
        text_content      = feature.get("text_content", [])
        clickable_elems   = feature.get("clickable_elements", [])
        external_links    = feature.get("external_links", [])
        ui_styles         = feature.get("ui_styles", [])
        components        = feature.get("components", [])
        flows             = feature.get("flows", [])
        validations       = feature.get("validations", [])
        states            = feature.get("states", [])
        interactions      = feature.get("interactions", [])
        raw_desc          = feature.get("raw_description", "")[:2000]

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

        text_block = (
            "\n--- Visible Text on Screen ---\n"
            + "\n".join(f'  - "{t[:150]}"' for t in text_content[:30])
            if text_content else ""
        )
        clickable_block = (
            "\n--- Clickable / Interactive Elements (MUST write test for each) ---\n"
            + "\n".join(f"  - {el}" for el in clickable_elems[:30])
            if clickable_elems else ""
        )
        links_block = (
            "\n--- External Links / Downloads ---\n"
            + "\n".join(f"  - {lnk}" for lnk in external_links[:10])
            if external_links else ""
        )
        ui_styles_block = (
            "\n--- UI Design Styles (use these for UI validation test cases) ---\n"
            + "\n".join(f"  - {s}" for s in ui_styles[:60])
            if ui_styles else ""
        )
        states_block = (
            "\n--- Design States ---\n"
            + "\n".join(f"  - {s}" for s in states[:20])
            if states else ""
        )
        interactions_block = (
            "\n--- Prototype Interactions ---\n"
            + "\n".join(f"  - {i}" for i in interactions[:20])
            if interactions else ""
        )

        few_shot = f"\n{_FEW_SHOT_EXAMPLES}\n" if _FEW_SHOT_EXAMPLES else ""

        # Strip Figma auto-generated IDs from the screen name before passing to Claude
        _auto_id_re = re.compile(
            r"^(Frame|Group|Rectangle|Vector|Ellipse|Polygon|Star|Component|Instance)\s+\d+$",
            re.IGNORECASE,
        )
        raw_screen_name = feature.get("name", "Unknown")
        screen_name = (
            "Screen"
            if _auto_id_re.match(raw_screen_name.strip())
            else raw_screen_name
        )

        return f"""Release: {release_name}
Feature / Screen: {screen_name}
PAGE TYPE: {page_type}
{few_shot}
--- UI Description ---
{raw_desc}
{text_block}
{clickable_block}
{links_block}
{ui_styles_block}
--- Components / Elements ---
{chr(10).join(comp_lines) or '(see description above)'}
{states_block}
{interactions_block}
--- User Flows ---
{chr(10).join(f'  - {f}' for f in flows[:20]) or '(infer from components)'}

--- Validation Rules ---
{chr(10).join(f'  - {v}' for v in validations[:15]) or '(infer common validations)'}

IMPORTANT: This is a {page_type} page.
⚠️  ONLY generate test cases for UI elements explicitly listed in this design. Do NOT invent functionality.
⚠️  NEVER reference Figma frame IDs (Frame XXXXXXX, Group XX, etc.) anywhere in your output.
⚠️  In Precondition, describe WHERE the user is using the actual page/screen name from the design (e.g. "User is on the MyMotor landing page", "User is on the Login screen") — never say "Frame XXXXXXX".

REQUIRED COVERAGE:
1. Write a test for EVERY clickable element listed above (buttons, links, nav items, cards, CTAs).
2. Write a test for EVERY external link / download button (verify it opens in a new tab).
3. Verify EVERY visible text section and heading is displayed correctly.
4. If cards/feature blocks are listed, write a test verifying the EXACT count and each card's content.
5. If stat counters or badges are present, write a test verifying they are displayed.
6. Cover all states, interactions, and flows listed.
7. For EVERY UI Design Style entry, write a UI validation test case verifying font, color, size, spacing, or border radius matches the spec.
8. Include NEGATIVE tests: missing section, wrong button label, missing image, wrong card count, CTA opening in same tab.
9. Include a responsive layout test (desktop + mobile viewport).

Generate 20–50 QA test cases as a JSON array only.

Generate 20-50 QA test cases as a JSON array only."""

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
            log.warning(f"PARSE_NO_JSON  feature={feature_name!r}  raw_preview={cleaned[:500]!r}")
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
