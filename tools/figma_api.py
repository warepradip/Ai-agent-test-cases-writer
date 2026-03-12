"""
FigmaAPIClient — fetches design structure from the Figma REST API.

Supports:
  - Direct file fetch via file key (extracted from a Figma link)
  - Project/file browsing via API key + team ID
"""

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse, unquote

import requests

FIGMA_BASE  = "https://api.figma.com/v1"
FILE_KEY_RE = re.compile(r"figma\.com/(?:file|design|proto)/([A-Za-z0-9_-]+)")

# Persistent cache file — survives bot restarts
_CACHE_FILE = Path(__file__).parent.parent / ".figma_pages_cache.json"
# In-memory cache: {file_key: {"pages": [...], "ts": time.time()}}
_PAGES_CACHE: Dict[str, Dict] = {}
_PAGES_CACHE_TTL = 3600  # 1 hour — pages rarely change


def _load_cache() -> None:
    """Load persistent cache from disk into memory on startup."""
    global _PAGES_CACHE
    try:
        if _CACHE_FILE.exists():
            _PAGES_CACHE = json.loads(_CACHE_FILE.read_text())
    except Exception:
        _PAGES_CACHE = {}


def _save_cache() -> None:
    """Persist the in-memory cache to disk."""
    try:
        _CACHE_FILE.write_text(json.dumps(_PAGES_CACHE))
    except Exception:
        pass


# Load cache on module import
_load_cache()


class FigmaAPIClient:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.headers = {"X-Figma-Token": api_key}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def verify(self) -> Dict[str, Any]:
        """Call /v1/me to verify the API key. Returns user info dict."""
        return self._get("/me")

    def get_team_projects(self, team_id: str) -> List[Dict]:
        """Return list of projects for a team."""
        resp = self._get(f"/teams/{team_id}/projects")
        return resp.get("projects", [])

    def get_project_files(self, project_id: str) -> List[Dict]:
        """Return list of files in a project."""
        resp = self._get(f"/projects/{project_id}/files")
        return resp.get("files", [])

    def get_file(self, file_key: str) -> Dict[str, Any]:
        """Fetch full Figma file document."""
        return self._get(f"/files/{file_key}")

    def get_file_pages(self, file_key: str) -> List[Dict[str, str]]:
        """
        Return a list of pages in the file as [{id, name}, ...].

        - Checks an in-memory cache first (TTL 5 min) to avoid hitting Figma
          repeatedly when the user retries quickly or hits a rate limit.
        - Enforces a hard 20s total wall-clock timeout via ThreadPoolExecutor.
        """
        # Serve from cache if fresh
        cached = _PAGES_CACHE.get(file_key)
        if cached and (time.time() - cached["ts"]) < _PAGES_CACHE_TTL:
            return cached["pages"]

        def _fetch():
            return self._get(f"/files/{file_key}", params={"depth": 1}, _retries=1)

        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(_fetch)
            try:
                resp = future.result(timeout=20)
            except FuturesTimeout:
                future.cancel()
                raise TimeoutError(
                    "Figma took too long to respond (>20s). "
                    "The file may be very large. Please try again in a moment."
                )

        pages = [
            {"id": p["id"], "name": p["name"]}
            for p in resp.get("document", {}).get("children", [])
            if p.get("type") == "CANVAS"
        ]

        # Store in memory + persist to disk (survives restarts)
        _PAGES_CACHE[file_key] = {"pages": pages, "ts": time.time()}
        _save_cache()
        return pages

    def extract_design_data(self, file_data: Dict, release_name: str) -> Dict:
        """Convert a Figma file document into the internal feature format."""
        document = file_data.get("document", {})
        features: List[dict] = []

        for page in document.get("children", []):
            page_name = page.get("name", "Page")
            for frame in page.get("children", []):
                feature = self._frame_to_feature(frame, page_name)
                if feature:
                    features.append(feature)

        if not features:
            features.append({
                "name": file_data.get("name", release_name),
                "source": "figma_api",
                "type": "screen",
                "components": [],
                "flows": [],
                "validations": [],
                "raw_description": f"Figma file: {file_data.get('name', release_name)}",
            })

        return {
            "release_name": release_name,
            "release_dir": "figma_api",
            "features": features,
        }

    @staticmethod
    def extract_file_key(url: str) -> Optional[str]:
        """Extract file key from a Figma URL."""
        match = FILE_KEY_RE.search(url)
        return match.group(1) if match else None

    @staticmethod
    def extract_team_id_from_url(text: str) -> Optional[str]:
        """
        Extract team ID from a Figma team URL or a raw numeric ID.

        Handles:
          https://www.figma.com/files/team/987654321/My-Team
          https://figma.com/files/987654321/...
          987654321   (raw number)
        """
        # Try URL pattern first
        match = re.search(r"figma\.com/files/(?:team/)?(\d{5,})", text)
        if match:
            return match.group(1)
        # Fallback: plain numeric string
        stripped = text.strip()
        if re.match(r"^\d{5,}$", stripped):
            return stripped
        return None

    @staticmethod
    def extract_node_id(url: str) -> Optional[str]:
        """
        Extract node-id from a Figma URL and convert to API format.

        URL format : ?node-id=8873-76498   (hyphen-separated)
        API format : 8873:76498            (colon-separated)
        """
        params = parse_qs(urlparse(url).query)
        raw = params.get("node-id", [None])[0]
        if raw:
            return raw.replace("-", ":")
        return None

    @staticmethod
    def extract_release_name(url: str) -> str:
        """
        Extract a clean release name from a Figma URL.
        Uses the design file name in the URL path, URL-decoded.
        Example: /design/ABC123/MM-Web-%7C-DEV → MM-Web-|-DEV
        """
        parsed = urlparse(url)
        parts  = [p for p in parsed.path.split("/") if p]
        # path = /design/<key>/<name>  →  name is parts[2]
        name = unquote(parts[2]) if len(parts) >= 3 else ""
        # Sanitize for use as a filename
        name = re.sub(r"[^\w\s\-]", "", name)   # strip special chars
        name = re.sub(r"\s+", "_", name.strip()) # spaces → underscores
        return name[:60] or "figma_release"

    def get_file_nodes(self, file_key: str, node_id: str) -> Dict[str, Any]:
        """
        Fetch specific nodes from a Figma file using the /nodes endpoint.
        Much faster than get_file() for large design files.

        Returns a dict shaped like a mini file_data so FigmaAnalyzer can
        process it the same way as a full file fetch.
        """
        resp = self._get(f"/files/{file_key}/nodes", params={"ids": node_id})
        nodes = resp.get("nodes", {})

        # Build a synthetic file_data document with only the requested nodes.
        # If the fetched node is a CANVAS/PAGE (when user selects a page by ID),
        # unwrap it so that its children (the actual FRAME nodes) become the
        # direct children of the synthetic PAGE — this is what FigmaAnalyzer expects.
        frame_children = []
        for nid, node_wrapper in nodes.items():
            doc = node_wrapper.get("document", {})
            if not doc:
                continue
            doc_type = doc.get("type", "")
            if doc_type in ("CANVAS", "PAGE"):
                # Unwrap: include the page's children (frames) directly
                frame_children.extend(doc.get("children", []))
            else:
                frame_children.append(doc)

        return {
            "name": resp.get("name", file_key),
            "document": {
                "id":   "0:0",
                "name": "Document",
                "type": "DOCUMENT",
                "children": [{
                    "id":       "0:1",
                    "name":     "Page 1",
                    "type":     "PAGE",
                    "children": frame_children,
                }],
            },
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get(self, path: str, params: Optional[Dict] = None, _retries: int = 3, timeout: int = 60) -> Dict:
        url = f"{FIGMA_BASE}{path}"
        for attempt in range(1, _retries + 1):
            resp = requests.get(url, headers=self.headers, params=params, timeout=timeout)

            if resp.status_code == 429:
                # Figma rate limit — honour Retry-After header if present, else backoff
                retry_after = int(resp.headers.get("Retry-After", 10 * attempt))
                if attempt < _retries:
                    time.sleep(retry_after)
                    continue
                raise ValueError(
                    f"Figma API rate limit reached (429). "
                    f"Too many requests were made in a short time. "
                    f"Please wait 30–60 seconds and try again."
                )

            if resp.status_code == 403:
                raise ValueError("Invalid Figma API key or insufficient permissions.")
            if resp.status_code == 404:
                raise ValueError("Figma resource not found. Check the file key or team ID.")

            resp.raise_for_status()
            return resp.json()

        raise ValueError("Figma API request failed after retries.")

    def _frame_to_feature(self, frame: Dict, page_name: str) -> Optional[Dict]:
        if not isinstance(frame, dict):
            return None
        if frame.get("type") not in ("FRAME", "COMPONENT", "GROUP", "SECTION"):
            return None
        components = self._collect_components(frame)
        return {
            "name": frame.get("name", "Screen"),
            "source": f"figma_api/{page_name}",
            "type": "screen",
            "components": components,
            "flows": self._infer_flows(frame, components),
            "validations": self._infer_validations(components),
            "raw_description": self._frame_to_text(frame, components),
        }

    def _collect_components(self, node: Dict, depth: int = 0) -> List[Dict]:
        if depth > 6:
            return []
        result: List[Dict] = []
        node_type = node.get("type", "")
        if node_type not in ("DOCUMENT", "PAGE", "CANVAS") and node.get("name"):
            result.append({
                "name": node.get("name", ""),
                "type": node_type,
                "visible": node.get("visible", True),
                "characters": node.get("characters", ""),
                "children_count": len(node.get("children", [])),
            })
        for child in node.get("children", []):
            result.extend(self._collect_components(child, depth + 1))
        return result

    @staticmethod
    def _infer_flows(frame: Dict, components: List[Dict]) -> List[str]:
        flows = []
        frame_name = frame.get("name", "screen")
        names_lower = [c["name"].lower() for c in components]
        if any("button" in n or "btn" in n for n in names_lower):
            flows.append(f"User taps buttons on {frame_name}")
        if any("input" in n or "field" in n or "text field" in n for n in names_lower):
            flows.append(f"User fills in form fields on {frame_name}")
        if any("nav" in n or "tab" in n or "menu" in n for n in names_lower):
            flows.append(f"User navigates using the navigation elements on {frame_name}")
        return flows

    @staticmethod
    def _infer_validations(components: List[Dict]) -> List[str]:
        seen: List[str] = []
        for comp in components:
            n = comp["name"].lower()
            if "email" in n and "Email must be valid format" not in seen:
                seen.append("Email must be valid format")
            if "password" in n and "Password must meet minimum length requirements" not in seen:
                seen.append("Password must meet minimum length requirements")
            if "phone" in n and "Phone number must be valid format" not in seen:
                seen.append("Phone number must be valid format")
            if ("required" in n or "mandatory" in n) and "Required fields must not be empty" not in seen:
                seen.append("Required fields must not be empty")
        return seen

    @staticmethod
    def _frame_to_text(frame: Dict, components: List[Dict]) -> str:
        lines = [f"Screen: {frame.get('name', 'Unknown')}"]
        for comp in components[:50]:
            line = f"  - [{comp['type']}] {comp['name']}"
            if comp.get("characters"):
                line += f': "{comp["characters"][:100]}"'
            lines.append(line)
        return "\n".join(lines)
