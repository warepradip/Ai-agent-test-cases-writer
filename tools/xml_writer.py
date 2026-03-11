"""
XMLWriter — exports QA test cases to a structured XML file.

File naming: <release_name>_test_cases.xml
"""

import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from config import OUTPUT_DIR
from rich.console import Console

console = Console()


def _indent(elem: ET.Element, level: int = 0) -> None:
    """Add readable indentation to an XML element tree (in-place)."""
    indent = "\n" + "  " * level
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = indent + "  "
        if not elem.tail or not elem.tail.strip():
            elem.tail = indent
        for child in elem:
            _indent(child, level + 1)
        # Fix last child tail
        if not child.tail or not child.tail.strip():  # type: ignore[reportPossiblyUnbound]
            child.tail = indent  # type: ignore[reportPossiblyUnbound]
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = indent
    if not level:
        elem.tail = "\n"


class XMLWriter:
    def __init__(self, release_name: str):
        self.release_name = release_name
        Path(OUTPUT_DIR).mkdir(exist_ok=True)
        safe_name = release_name.replace(" ", "_").replace("/", "-").replace("\\", "-")
        self.output_path = Path(OUTPUT_DIR) / f"{safe_name}_test_cases.xml"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def write(self, test_cases: List[Dict[str, Any]]) -> str:
        """Write test cases to XML and return the file path string."""
        root = ET.Element("testcases")
        root.set("release", self.release_name)
        root.set("generated", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        root.set("total", str(len(test_cases)))

        for tc in test_cases:
            tc_elem = ET.SubElement(root, "testcase")
            ET.SubElement(tc_elem, "title").text       = tc.get("title", "")
            ET.SubElement(tc_elem, "feature").text     = tc.get("feature", "")
            ET.SubElement(tc_elem, "precondition").text = tc.get("precondition", "")
            ET.SubElement(tc_elem, "steps").text       = tc.get("steps", "")
            ET.SubElement(tc_elem, "results").text     = tc.get("expected_result", "")
            ET.SubElement(tc_elem, "type").text        = tc.get("type", "Positive")
            ET.SubElement(tc_elem, "priority").text    = tc.get("priority", "Medium")

        _indent(root)
        tree = ET.ElementTree(root)
        tree.write(
            str(self.output_path),
            encoding="unicode",
            xml_declaration=True,
        )
        console.print(f"  [green]✓[/] XML saved: [bold]{self.output_path}[/]")
        return str(self.output_path)

    def output_exists(self) -> bool:
        return self.output_path.exists()
