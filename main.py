#!/usr/bin/env python3
"""
QA Automation AI Agent
======================
Generates professional QA test cases from local Figma design folders
or directly from a live Figma file URL.

Usage:
    python main.py "Generate test cases for <release_name>"
    python main.py --figma-url https://www.figma.com/file/ABC123/MyApp --release-name v2_login
    python main.py                    # interactive mode
"""

import re
import sys
from datetime import datetime
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

from config import FIGMA_API_KEY, FIGMA_DESIGNS_DIR, OUTPUT_DIR
from tools import ExcelWriter, FigmaAnalyzer, FigmaAPIClient, FigmaReader, SlackNotifier, TestCaseGenerator

console = Console()

BANNER = """
  ██████   █████       ████████ ███████  ███████ ████████
 ██    ██ ██   ██         ██    ██      ██          ██
 ██    ██ ███████         ██    █████    ███████     ██
 ██ ▄▄ ██ ██   ██         ██    ██            ██     ██
  ██████  ██   ██  ██     ██    ███████  ███████     ██
     ▀▀                                       AGENT
"""


def validate_environment() -> None:
    import shutil
    if not shutil.which("claude"):
        console.print("[red bold]ERROR:[/] Claude Code CLI not found.")
        console.print("Install it from: [bold]https://claude.ai/download[/]")
        sys.exit(1)


def run_agent_figma_url(figma_url: str, release_name: Optional[str] = None) -> None:
    """Fetch a live Figma file, deep-analyse it, then generate test cases."""
    notifier = SlackNotifier()
    start_time = datetime.now()

    # ── Resolve API key ────────────────────────────────────────────────
    api_key = FIGMA_API_KEY
    if not api_key:
        api_key = console.input(
            "[cyan]Figma API key not set in .env. Enter your Personal Access Token: [/]"
        ).strip()
        if not api_key:
            console.print("[red]No Figma API key provided. Exiting.[/]")
            sys.exit(1)

    # ── Resolve file key, node, release name ──────────────────────────
    file_key = FigmaAPIClient.extract_file_key(figma_url)
    if not file_key:
        console.print(f"[red bold]✗ Could not extract file key from URL:[/] {figma_url}")
        sys.exit(1)

    node_id = FigmaAPIClient.extract_node_id(figma_url)
    if not release_name:
        release_name = FigmaAPIClient.extract_release_name(figma_url) or file_key[:12]

    console.print(Rule(f"[bold cyan]Figma URL mode — Release: {release_name}[/]"))
    if node_id:
        console.print(f"  [dim]Specific frame node: {node_id}[/]")
    console.print()

    # ── Step 1: Fetch Figma data ───────────────────────────────────────
    console.print("[bold]Step 1/5[/] — Fetching Figma design ...")
    try:
        client = FigmaAPIClient(api_key)
        client.verify()
        if node_id:
            file_data = client.get_file_nodes(file_key, node_id)
            console.print(f"  [green]✓[/] Fetched frame node: [bold]{node_id}[/] from [bold]{file_data.get('name', file_key)}[/]")
        else:
            file_data = client.get_file(file_key)
            console.print(f"  [green]✓[/] Fetched full file: [bold]{file_data.get('name', file_key)}[/]")
    except Exception as exc:
        msg = f"Figma API error: {exc}"
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    # ── Step 2: Deep analysis ──────────────────────────────────────────
    console.print("[bold]Step 2/5[/] — Analysing design structure ...")
    analyzer = FigmaAnalyzer(file_data, release_name)
    design_data = analyzer.analyze()
    features = design_data.get("features", [])
    console.print(
        f"  [green]✓[/] {len(features)} screen(s) | "
        f"{sum(len(f.get('states', [])) for f in features)} state(s) | "
        f"{sum(len(f.get('interactions', [])) for f in features)} interaction(s)"
    )
    console.print()

    # ── Step 3: Generate test cases ────────────────────────────────────
    console.print("[bold]Step 3/5[/] — Generating test cases with Claude ...")
    try:
        generator = TestCaseGenerator()
        test_cases = generator.generate(design_data)
    except Exception as exc:
        msg = f"Test case generation error: {exc}"
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    if not test_cases:
        msg = "No test cases were generated."
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    console.print(f"\n  [bold]Total:[/] {len(test_cases)} test case(s) generated\n")

    # ── Step 4: Export to Excel ────────────────────────────────────────
    console.print("[bold]Step 4/5[/] — Exporting to Excel ...")
    writer = ExcelWriter(release_name)

    if writer.output_exists():
        console.print(
            f"  [yellow]⚠[/] File already exists: [bold]{writer.output_path}[/]"
        )
        overwrite = console.input("  Overwrite? [y/N]: ").strip().lower()
        if overwrite != "y":
            console.print("  [dim]Skipped.[/]")
            return

    try:
        excel_path = writer.write(test_cases)
    except Exception as exc:
        msg = f"Excel export error: {exc}"
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    # ── Step 5: Summary + Slack ────────────────────────────────────────
    elapsed = (datetime.now() - start_time).total_seconds()
    console.print()
    console.print(Rule("[bold green]✅ Generation Complete[/]"))
    console.print(Panel(
        f"[bold]Release:[/]               {release_name}\n"
        f"[bold]Figma File:[/]            {file_data.get('name', file_key)}\n"
        f"[bold]Screens Analysed:[/]      {len(features)}\n"
        f"[bold]Test Cases Generated:[/]  {len(test_cases)}\n"
        f"[bold]Excel File:[/]            {excel_path}\n"
        f"[bold]Time Elapsed:[/]          {elapsed:.1f}s",
        title="Summary",
        border_style="green",
    ))

    console.print("\n[bold]Step 5/5[/] — Sending Slack notification ...")
    notifier.notify_success(
        release_name=release_name,
        feature_count=len(features),
        total_test_cases=len(test_cases),
        excel_file=excel_path,
    )
    console.print("\n[green]Done![/] ✓")


def extract_release_name(user_input: str) -> Optional[str]:
    """Parse 'Generate test cases for <release_name>' or return plain input."""
    pattern = r"generate\s+test\s+cases?\s+for\s+(.+)"
    match = re.search(pattern, user_input.strip(), re.IGNORECASE)
    if match:
        return match.group(1).strip().strip("\"'")
    return user_input.strip() or None


def run_agent(release_name: str) -> None:
    notifier = SlackNotifier()
    start_time = datetime.now()

    console.print(Rule(f"[bold cyan]Release: {release_name}[/]"))
    console.print()

    # ── Step 1 & 2: Read Figma designs ────────────────────────────────
    console.print("[bold]Step 1/5[/] — Reading Figma designs ...")
    try:
        reader = FigmaReader(release_name)
        design_data = reader.read()
    except (FileNotFoundError, ValueError) as exc:
        msg = str(exc)
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    features = design_data.get("features", [])
    console.print(f"  Found [bold]{len(features)}[/] feature(s)\n")

    # ── Step 3 & 4: Generate test cases ──────────────────────────────
    console.print("[bold]Step 2/5[/] — Generating test cases with Claude Opus 4.6 ...")
    try:
        generator = TestCaseGenerator()
        test_cases = generator.generate(design_data)
    except Exception as exc:
        msg = f"Test case generation error: {exc}"
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    if not test_cases:
        msg = "No test cases were generated. Check your design files."
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    console.print(f"\n  [bold]Total:[/] {len(test_cases)} test case(s) generated\n")

    # ── Step 5: Export to Excel ───────────────────────────────────────
    console.print("[bold]Step 3/5[/] — Exporting to Excel ...")
    writer = ExcelWriter(release_name)

    if writer.output_exists():
        console.print(
            f"  [yellow]⚠[/] File already exists: [bold]{writer.output_path}[/]"
        )
        overwrite = console.input("  Overwrite? [y/N]: ").strip().lower()
        if overwrite != "y":
            console.print("  [dim]Skipped. Rename or delete the existing file.[/]")
            return

    try:
        excel_path = writer.write(test_cases)
    except Exception as exc:
        msg = f"Excel export error: {exc}"
        console.print(f"\n[red bold]✗ Failed:[/] {msg}")
        notifier.notify_failure(release_name, msg)
        return

    # ── Step 6 & 7: Summary + Slack ──────────────────────────────────
    elapsed = (datetime.now() - start_time).total_seconds()
    console.print()
    console.print(Rule("[bold green]✅ Generation Complete[/]"))
    console.print(Panel(
        f"[bold]Release:[/]               {release_name}\n"
        f"[bold]Features Processed:[/]    {len(features)}\n"
        f"[bold]Test Cases Generated:[/]  {len(test_cases)}\n"
        f"[bold]Excel File:[/]            {excel_path}\n"
        f"[bold]Time Elapsed:[/]          {elapsed:.1f}s",
        title="Summary",
        border_style="green",
    ))

    console.print("\n[bold]Step 4/5[/] — Sending Slack notification ...")
    notifier.notify_success(
        release_name=release_name,
        feature_count=len(features),
        total_test_cases=len(test_cases),
        excel_file=excel_path,
    )
    console.print("\n[bold]Step 5/5[/] — Done! ✓")


def interactive_mode() -> None:
    console.print("[bold]Enter your command:[/]")
    console.print('  Example: [italic]Generate test cases for v2.1_login[/]')
    console.print('  Or just the release name: [italic]v2.1_login[/]')
    console.print()
    user_input = console.input("[cyan]> [/]").strip()
    if not user_input:
        console.print("[red]No input provided. Exiting.[/]")
        sys.exit(0)
    release_name = extract_release_name(user_input)
    if not release_name:
        console.print("[red]Could not parse release name. Exiting.[/]")
        sys.exit(1)
    run_agent(release_name)


def main() -> None:
    console.print(f"[bold cyan]{BANNER}[/]")
    console.print(Panel(
        f"[bold]Figma Designs Dir:[/] {FIGMA_DESIGNS_DIR}/\n"
        f"[bold]Output Dir:[/]        {OUTPUT_DIR}/\n"
        f"[bold]Powered by:[/]        Claude Pro Plan (claude -p)",
        title="QA Automation AI Agent",
        border_style="cyan",
    ))
    console.print()

    validate_environment()

    # ── --figma-url mode ───────────────────────────────────────────────
    args = sys.argv[1:]
    if "--figma-url" in args:
        idx = args.index("--figma-url")
        if idx + 1 >= len(args):
            console.print("[red]--figma-url requires a URL argument.[/]")
            sys.exit(1)
        figma_url = args[idx + 1]
        release_name: Optional[str] = None
        if "--release-name" in args:
            ri = args.index("--release-name")
            if ri + 1 < len(args):
                release_name = args[ri + 1]
        run_agent_figma_url(figma_url, release_name)
        return

    # ── Normal / interactive mode ──────────────────────────────────────
    if args:
        user_input = " ".join(args)
        release_name = extract_release_name(user_input)
        if not release_name:
            console.print(f"[red]Could not parse release name from: {user_input!r}[/]")
            sys.exit(1)
    else:
        release_name = None

    if release_name:
        run_agent(release_name)
    else:
        interactive_mode()


if __name__ == "__main__":
    main()
