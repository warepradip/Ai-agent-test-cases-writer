"""
FigmaReader — reads local Figma design files from Figma_Designs/<release>/
Supports:
  - .json  : Figma REST-API exports or hand-crafted component descriptors
  - .txt / .md : plain-text UI descriptions
  - .figma : treated as JSON (Figma's binary format is not parsed; only
             JSON-encoded .figma files are supported)
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import FIGMA_DESIGNS_DIR
from rich.console import Console

console = Console()


class FigmaReader:
    def __init__(self, release_name: str):
        self.release_name = release_name
        self.release_dir = Path(FIGMA_DESIGNS_DIR) / release_name

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def read(self) -> Dict[str, Any]:
        """Return a dict with release metadata and a list of feature dicts."""
        if not self.release_dir.exists():
            raise FileNotFoundError(
                f"Design folder not found: {self.release_dir}\n"
                f"Please create it and add your design files."
            )

        files = list(self.release_dir.iterdir())
        if not files:
            raise ValueError(
                f"Design folder is empty: {self.release_dir}\n"
                f"Please add .json, .txt, or .md design files."
            )

        features: List[dict] = []
        for file_path in sorted(files):
            if file_path.is_dir():
                features.extend(self._read_directory(file_path))
            elif file_path.suffix in {".json", ".figma"}:
                features.extend(self._read_json_file(file_path))
            elif file_path.suffix in {".txt", ".md"}:
                features.extend(self._read_text_file(file_path))
            else:
                console.print(f"  [dim]Skipping unsupported file: {file_path.name}[/]")

        if not features:
            raise ValueError(
                f"No parseable design content found in {self.release_dir}. "
                "Add .json / .txt / .md files describing the UI."
            )

        console.print(
            f"  [green]✓[/] Read {len(features)} feature(s) from "
            f"[bold]{self.release_dir}[/]"
        )
        return {
            "release_name": self.release_name,
            "release_dir": str(self.release_dir),
            "features": features,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_directory(self, dir_path: Path) -> List[dict]:
        """Treat each sub-directory as a named feature group."""
        components: List[dict] = []
        for child in sorted(dir_path.iterdir()):
            if child.suffix in {".json", ".figma"}:
                components.extend(self._read_json_file(child))
            elif child.suffix in {".txt", ".md"}:
                components.extend(self._read_text_file(child))
        if components:
            return [
                {
                    "name": dir_path.name,
                    "source": str(dir_path),
                    "type": "feature_group",
                    "components": components,
                    "raw_description": self._components_to_text(components),
                }
            ]
        return []

    # ---- JSON / Figma export -----------------------------------------

    def _read_json_file(self, path: Path) -> List[dict]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            console.print(f"  [yellow]Warning:[/] Could not parse {path.name}: {exc}")
            return []

        if isinstance(data, list):
            return [self._normalise_feature(item, path) for item in data if isinstance(item, dict)]

        if isinstance(data, dict):
            # Figma REST-API format: document → pages → frames → children
            if "document" in data:
                return self._extract_figma_export(data, path)
            # Single feature descriptor
            return [self._normalise_feature(data, path)]

        return []

    def _extract_figma_export(self, data: dict, path: Path) -> List[dict]:
        """Walk Figma REST-API document tree and extract top-level frames."""
        features: List[dict] = []
        pages = (
            data.get("document", {}).get("children", [])
            or data.get("children", [])
        )
        for page in pages:
            for frame in page.get("children", []):
                feature = self._frame_to_feature(frame, path)
                if feature:
                    features.append(feature)
        return features or [self._normalise_feature(data, path)]

    def _frame_to_feature(self, frame: dict, path: Path) -> Optional[dict]:
        if not isinstance(frame, dict):
            return None
        components = self._collect_components(frame)
        return {
            "name": frame.get("name", path.stem),
            "source": str(path),
            "type": "screen",
            "components": components,
            "raw_description": self._frame_to_text(frame),
        }

    def _collect_components(self, node: dict, depth: int = 0) -> List[dict]:
        """Recursively collect UI component nodes."""
        if depth > 6:
            return []
        result: List[dict] = []
        node_type = node.get("type", "")
        if node_type not in {"DOCUMENT", "PAGE", "CANVAS", "FRAME"} and node.get("name"):
            result.append(
                {
                    "name": node.get("name", ""),
                    "type": node_type,
                    "visible": node.get("visible", True),
                    "characters": node.get("characters", ""),
                    "children_count": len(node.get("children", [])),
                }
            )
        for child in node.get("children", []):
            result.extend(self._collect_components(child, depth + 1))
        return result

    def _frame_to_text(self, frame: dict) -> str:
        lines = [f"Screen: {frame.get('name', 'Unknown')}"]
        for comp in self._collect_components(frame):
            lines.append(f"  - [{comp['type']}] {comp['name']}")
            if comp.get("characters"):
                lines.append(f"      Text: {comp['characters'][:120]}")
        return "\n".join(lines)

    def _normalise_feature(self, data: dict, path: Path) -> dict:
        """Convert an arbitrary JSON object into a normalised feature dict."""
        return {
            "name": data.get("name") or data.get("title") or data.get("feature") or path.stem,
            "source": str(path),
            "type": data.get("type", "feature"),
            "components": data.get("components") or data.get("elements") or [],
            "flows": data.get("flows") or data.get("user_flows") or [],
            "validations": data.get("validations") or data.get("rules") or [],
            "raw_description": data.get("description") or json.dumps(data, indent=2)[:2000],
        }

    # ---- Text / Markdown ---------------------------------------------

    def _read_text_file(self, path: Path) -> List[dict]:
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            return []

        # Split on H1/H2 headings to detect multiple features in one file
        import re
        sections = re.split(r"\n(?=#{1,2} )", text)
        features: List[dict] = []
        for section in sections:
            name_match = re.match(r"^#{1,2} (.+)", section)
            name = name_match.group(1).strip() if name_match else path.stem
            features.append(
                {
                    "name": name,
                    "source": str(path),
                    "type": "text_description",
                    "components": self._extract_bullet_items(section),
                    "flows": [],
                    "validations": [],
                    "raw_description": section[:3000],
                }
            )
        return features

    @staticmethod
    def _extract_bullet_items(text: str) -> List[dict]:
        import re
        items = []
        for line in text.splitlines():
            m = re.match(r"^\s*[-*•]\s+(.+)", line)
            if m:
                items.append({"name": m.group(1).strip(), "type": "element"})
        return items

    @staticmethod
    def _components_to_text(components: List[dict]) -> str:
        lines = []
        for c in components:
            lines.append(f"  - [{c.get('type', 'unknown')}] {c.get('name', '')}")
            if c.get("raw_description"):
                lines.append(f"    {c['raw_description'][:200]}")
        return "\n".join(lines)
