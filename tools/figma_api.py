"""
FigmaAPIClient — fetches design structure from the Figma REST API.

Supports:
  - Direct file fetch via file key (extracted from a Figma link)
  - Project/file browsing via API key + team ID
"""

import json
import logging
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse, unquote

import requests

log = logging.getLogger(__name__)

FIGMA_BASE    = "https://api.figma.com/v1"
FILE_KEY_RE   = re.compile(r"figma\.com/(?:file|design|proto)/([A-Za-z0-9_-]+)")
# Matches Figma auto-generated frame names like "Frame 1618873644" or "Group 23"
_AUTO_NAME_RE = re.compile(r"^(Frame|Group|Rectangle|Vector|Ellipse|Polygon|Star|Component|Instance)\s+\d+$", re.IGNORECASE)

# ── Pages cache (persistent) ──────────────────────────────────────────
# Survives bot restarts. {file_key: {"pages": [...], "ts": float}}
_CACHE_FILE      = Path(__file__).parent.parent / ".figma_pages_cache.json"
_PAGES_CACHE: Dict[str, Dict] = {}
_PAGES_CACHE_TTL = 3600  # 1 hour

# ── File content cache (in-memory only) ───────────────────────────────
# Caches full get_file() and get_file_nodes() responses for 2 hours.
# Not persisted to disk — responses can be megabytes.
_FILE_CACHE: Dict[str, Dict]  = {}
_FILE_CACHE_TTL  = 7200        # 2 hours (designs rarely change mid-session)
_FILE_CACHE_MAX  = 20          # evict oldest if over this limit
_FILE_CACHE_LOCK = threading.Lock()

# ── In-flight coalescing ───────────────────────────────────────────────
# If two threads request the same cache_key simultaneously, the second
# waits for the first to finish and reads from cache instead of fetching.
_INFLIGHT: Dict[str, threading.Event] = {}
_INFLIGHT_LOCK = threading.Lock()

# ── Self-throttle: proactive rate-limit budget (per API key) ─────────
# Tracks outgoing request timestamps per API key; sleeps before sending
# if too many requests were made recently — fires before Figma returns 429.
# Keyed by first 8 chars of the API key to avoid logging secrets.
_REQUEST_TIMESTAMPS: Dict[str, List[float]] = {}
_REQUEST_LOCK        = threading.Lock()
_REQUEST_WINDOW_SECS = 60    # 1-minute sliding window
# Tier 1 endpoints (/files/{key}) allow 10/min on Starter — use 8 to stay safe.
# Even on Pro (15/min) or Org (20/min), 8 is always safe and avoids 429s.
_REQUEST_WINDOW_MAX  = 8


def _load_cache() -> None:
    """Load persistent pages cache from disk into memory on startup."""
    global _PAGES_CACHE
    try:
        if _CACHE_FILE.exists():
            _PAGES_CACHE = json.loads(_CACHE_FILE.read_text())
    except Exception:
        _PAGES_CACHE = {}


def _save_cache() -> None:
    """Persist the in-memory pages cache to disk."""
    try:
        _CACHE_FILE.write_text(json.dumps(_PAGES_CACHE))
    except Exception as exc:
        import logging as _logging
        _logging.getLogger("qa-agent").warning(f"Cache write failed (non-critical): {exc}")


def _file_cache_get(key: str) -> Optional[Dict]:
    """Return cached file data if still fresh, else None."""
    with _FILE_CACHE_LOCK:
        entry = _FILE_CACHE.get(key)
        if entry and (time.time() - entry["ts"]) < _FILE_CACHE_TTL:
            return entry["data"]
        if entry:          # expired
            del _FILE_CACHE[key]
        return None


def _file_cache_set(key: str, data: Dict) -> None:
    """Store data in the file content cache, evicting the oldest entry if full."""
    with _FILE_CACHE_LOCK:
        if len(_FILE_CACHE) >= _FILE_CACHE_MAX:
            oldest = min(_FILE_CACHE, key=lambda k: _FILE_CACHE[k]["ts"])
            del _FILE_CACHE[oldest]
        _FILE_CACHE[key] = {"data": data, "ts": time.time()}


def _coalesced_fetch(cache_key: str, fetch_fn) -> Dict:
    """
    Fetch with deduplication: if another thread is already fetching the same
    cache_key, wait for it to finish and return the cached result.
    Prevents duplicate simultaneous Figma API calls for the same resource.
    """
    # Fast path — already cached
    data = _file_cache_get(cache_key)
    if data is not None:
        return data

    with _INFLIGHT_LOCK:
        if cache_key in _INFLIGHT:
            event = _INFLIGHT[cache_key]   # waiter path
            is_fetcher = False
        else:
            event = threading.Event()
            _INFLIGHT[cache_key] = event
            is_fetcher = True

    if not is_fetcher:
        # Wait for the fetcher thread to finish (up to 90s)
        event.wait(timeout=90)
        result = _file_cache_get(cache_key)
        if result is not None:
            return result
        raise TimeoutError("Figma fetch by another request timed out. Please try again.")

    # Fetcher path — do the real call
    try:
        result = fetch_fn()
        _file_cache_set(cache_key, result)
        return result
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(cache_key, None)
        event.set()   # wake up any waiters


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
        """Fetch full Figma file document. Cached in memory for 2 hours."""
        cache_key = f"file:{file_key}"
        result = _coalesced_fetch(cache_key, lambda: self._get(f"/files/{file_key}"))
        # Backfill pages cache so future get_file_pages() calls are free
        if file_key not in _PAGES_CACHE or (time.time() - _PAGES_CACHE[file_key]["ts"]) >= _PAGES_CACHE_TTL:
            pages = [
                {"id": p["id"], "name": p["name"]}
                for p in result.get("document", {}).get("children", [])
                if p.get("type") == "CANVAS"
            ]
            if pages:
                _PAGES_CACHE[file_key] = {"pages": pages, "ts": time.time()}
                _save_cache()
        return result

    def get_file_pages(self, file_key: str) -> List[Dict[str, str]]:
        """
        Return a list of pages in the file as [{id, name}, ...].

        - Checks an in-memory cache first (TTL 5 min) to avoid hitting Figma
          repeatedly when the user retries quickly or hits a rate limit.
        - Enforces a hard 20s total wall-clock timeout via ThreadPoolExecutor.
        """
        # Serve from pages cache if fresh
        cached = _PAGES_CACHE.get(file_key)
        if cached and (time.time() - cached["ts"]) < _PAGES_CACHE_TTL:
            log.debug(f"get_file_pages CACHE HIT  file={file_key}")
            return cached["pages"]

        # Check if the full file is already in memory cache — extract pages for free
        full_file = _file_cache_get(f"file:{file_key}")
        if full_file is not None:
            pages = [
                {"id": p["id"], "name": p["name"]}
                for p in full_file.get("document", {}).get("children", [])
                if p.get("type") == "CANVAS"
            ]
            log.debug(f"get_file_pages FROM FILE CACHE  file={file_key}  pages={len(pages)}")
            _PAGES_CACHE[file_key] = {"pages": pages, "ts": time.time()}
            _save_cache()
            return pages

        def _fetch():
            return self._get(f"/files/{file_key}", params={"depth": 1}, _retries=3)

        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(_fetch)
            try:
                resp = future.result(timeout=120)  # allow time for up to 3 retries with backoff
            except FuturesTimeout:
                future.cancel()
                raise TimeoutError(
                    "Figma took too long to respond (>120s). "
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
        process it the same way as a full file fetch. Cached for 30 min.
        """
        cache_key = f"nodes:{file_key}:{node_id}"

        def _fetch_and_build() -> Dict[str, Any]:
            resp  = self._get(f"/files/{file_key}/nodes", params={"ids": node_id})
            nodes = resp.get("nodes", {})

            # Build a synthetic file_data document with only the requested nodes.
            # If the fetched node is a CANVAS/PAGE (when user selects a page by ID),
            # unwrap it so that its children (the actual FRAME nodes) become the
            # direct children of the synthetic PAGE — this is what FigmaAnalyzer expects.
            frame_children: List[Dict] = []
            for nid, node_wrapper in nodes.items():
                doc = node_wrapper.get("document", {})
                if not doc:
                    continue
                doc_type = doc.get("type", "")
                if doc_type in ("CANVAS", "PAGE"):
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

        return _coalesced_fetch(cache_key, _fetch_and_build)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get(self, path: str, params: Optional[Dict] = None, _retries: int = 3, timeout: int = 60) -> Dict:
        url = f"{FIGMA_BASE}{path}"
        # Use first 8 chars of key as a safe bucket identifier (never logs full key)
        key_bucket = self.api_key[:8] if self.api_key else "anon"

        # ── Self-throttle: sleep proactively if this key is sending too fast ──
        with _REQUEST_LOCK:
            now = time.time()
            bucket = _REQUEST_TIMESTAMPS.setdefault(key_bucket, [])
            bucket[:] = [t for t in bucket if now - t < _REQUEST_WINDOW_SECS]
            if len(bucket) >= _REQUEST_WINDOW_MAX:
                sleep_secs = _REQUEST_WINDOW_SECS - (now - bucket[0]) + 1.0
                log.warning(
                    f"Self-throttle [{key_bucket}]: {len(bucket)} requests in last "
                    f"{_REQUEST_WINDOW_SECS}s — sleeping {sleep_secs:.1f}s"
                )
                time.sleep(sleep_secs)
            bucket.append(time.time())

        for attempt in range(1, _retries + 1):
            resp = requests.get(url, headers=self.headers, params=params, timeout=timeout)

            if resp.status_code == 429:
                retry_after_raw = resp.headers.get("Retry-After")
                retry_after_secs = int(retry_after_raw) if retry_after_raw else None

                # Build human-readable wait hint
                def _wait_hint(secs: Optional[int]) -> str:
                    if secs is None:
                        return "try again in 1–2 hours"
                    mins = secs // 60
                    if mins >= 60:
                        return f"~{mins // 60}h {mins % 60}m"
                    return f"~{mins} minute(s)" if mins > 0 else f"~{secs} seconds"

                # If Figma says wait more than 5 minutes, don't retry — raise immediately.
                # Sleeping 55 hours mid-request is never useful.
                if retry_after_secs and retry_after_secs > 300:
                    wait_msg = f"Figma says wait {_wait_hint(retry_after_secs)} (Retry-After: {retry_after_secs}s)."
                    log.warning(f"Figma 429 [{key_bucket}] — long rate limit ({retry_after_secs}s), not retrying")
                    raise ValueError(f"FIGMA_RATE_LIMIT_429|{wait_msg}")

                # Short rate limit (≤5 min) — exponential backoff with ±20% jitter
                base_wait  = retry_after_secs if retry_after_secs else (2 ** attempt * 5)
                retry_wait = int(base_wait * random.uniform(0.8, 1.2))
                if attempt < _retries:
                    log.warning(f"Figma 429 [{key_bucket}] — sleeping {retry_wait}s (attempt {attempt}/{_retries})")
                    time.sleep(retry_wait)
                    continue
                # All retries exhausted
                wait_msg = f"Figma says wait {_wait_hint(retry_after_secs)}."
                raise ValueError(f"FIGMA_RATE_LIMIT_429|{wait_msg}")

            if resp.status_code == 403:
                raise ValueError("Invalid Figma API key or insufficient permissions.")
            if resp.status_code == 404:
                raise ValueError("Figma resource not found. Check the file key or team ID.")

            resp.raise_for_status()
            return resp.json()

        raise ValueError("Figma API request failed after retries.")

    @staticmethod
    def _infer_screen_name(frame: Dict, components: List[Dict]) -> str:
        """
        Return a human-readable screen name.
        If the Figma frame has an auto-generated ID name (e.g. 'Frame 1618873644'),
        derive a meaningful name from the largest visible text or first named component.
        """
        raw_name = frame.get("name", "").strip()
        if raw_name and not _AUTO_NAME_RE.match(raw_name):
            return raw_name  # designer gave it a real name — use it

        # Try largest TEXT node content as the screen label
        text_nodes = [
            c for c in components
            if c.get("type") == "TEXT" and c.get("characters", "").strip()
        ]
        if text_nodes:
            best = max(text_nodes[:15], key=lambda c: len(c.get("characters", "")))
            label = best["characters"].strip()[:50]
            if label:
                return label

        # Fall back to the first non-auto-named child component
        for c in components[:10]:
            cname = c.get("name", "").strip()
            if cname and not _AUTO_NAME_RE.match(cname):
                return cname[:50]

        # Last resort — keep the original name even if it's an ID
        return raw_name or "Screen"

    def _frame_to_feature(self, frame: Dict, page_name: str) -> Optional[Dict]:
        if not isinstance(frame, dict):
            return None
        if frame.get("type") not in ("FRAME", "COMPONENT", "GROUP", "SECTION"):
            return None
        components = self._collect_components(frame)
        return {
            "name": self._infer_screen_name(frame, components),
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
