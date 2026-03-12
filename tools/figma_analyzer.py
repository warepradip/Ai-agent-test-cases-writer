"""
FigmaAnalyzer — deep analysis of a Figma document.

Extracts:
  - Screen hierarchy and component tree
  - Page type classification (landing, form, dashboard, etc.)
  - All visible text content (headlines, CTAs, labels, body copy)
  - Clickable elements with their labels and destinations
  - External links (App Store, Google Play, URLs)
  - Prototype interaction / navigation links
  - Component variants and states (hover, pressed, error, disabled, loading, empty)
  - Inferred user flows and validation rules
"""

import re
from typing import Any, Dict, List, Optional, Tuple


# ──────────────────────────────────────────────────────────────────────────────
# State keywords used to infer component states from layer names
# ──────────────────────────────────────────────────────────────────────────────
_STATE_KEYWORDS: Dict[str, str] = {
    "error":       "Error state",
    "disabled":    "Disabled state",
    "loading":     "Loading / skeleton state",
    "empty":       "Empty / zero-data state",
    "success":     "Success / confirmation state",
    "hover":       "Hover state",
    "pressed":     "Pressed / active state",
    "focus":       "Focused input state",
    "active":      "Active / selected state",
    "inactive":    "Inactive / deselected state",
    "checked":     "Checked state",
    "unchecked":   "Unchecked state",
    "selected":    "Selected state",
    "warning":     "Warning state",
    "skeleton":    "Skeleton loading state",
    "placeholder": "Placeholder / empty field state",
}

_TRIGGER_LABELS: Dict[str, str] = {
    "ON_CLICK":      "on tap/click",
    "ON_HOVER":      "on hover",
    "ON_PRESS":      "on long-press",
    "ON_DRAG":       "on drag",
    "ON_KEY_DOWN":   "on key press",
    "AFTER_TIMEOUT": "after timeout",
    "MOUSE_ENTER":   "on mouse enter",
    "MOUSE_LEAVE":   "on mouse leave",
}

_ACTION_LABELS: Dict[str, str] = {
    "NAVIGATE":      "navigate to",
    "SWAP":          "swap component with",
    "OVERLAY":       "show overlay",
    "SCROLL_TO":     "scroll to",
    "CLOSE_OVERLAY": "close overlay",
    "BACK":          "go back",
    "URL":           "open URL",
    "NODE":          "navigate to frame",
}

# ──────────────────────────────────────────────────────────────────────────────
# Page type classification signals
# ──────────────────────────────────────────────────────────────────────────────
_PAGE_TYPE_SIGNALS: Dict[str, List[str]] = {
    "landing":   ["hero", "download", "app store", "google play", "trusted by", "cta",
                  "get it on", "learn more", "explore", "banner", "feature card", "tagline"],
    "auth":      ["login", "sign in", "sign up", "register", "password", "otp", "forgot",
                  "verify", "email", "phone number", "create account"],
    "form":      ["form", "input", "submit", "field", "required", "select", "checkbox",
                  "radio", "dropdown", "textarea", "date picker"],
    "dashboard": ["dashboard", "stats", "overview", "total", "revenue", "chart", "graph",
                  "summary", "analytics", "kpi", "metric"],
    "profile":   ["profile", "avatar", "account", "settings", "preferences", "my account",
                  "personal info", "edit profile"],
    "listing":   ["list", "feed", "card", "item", "filter", "sort", "search results",
                  "no results", "pagination", "load more"],
    "detail":    ["detail", "description", "spec", "info", "product", "service detail",
                  "back button", "breadcrumb"],
    "payment":   ["payment", "checkout", "billing", "card number", "cvv", "expiry",
                  "upi", "net banking", "pay now", "order summary"],
    "navigation":["tab bar", "bottom bar", "sidebar", "drawer", "menu", "hamburger"],
}


class FigmaAnalyzer:
    """Analyses a Figma REST-API document and returns enriched feature data."""

    def __init__(self, file_data: Dict[str, Any], release_name: str = ""):
        self.file_data = file_data
        self.release_name = release_name or file_data.get("name", "unknown")
        self._node_index: Dict[str, Dict] = {}
        self._build_node_index(file_data.get("document", {}))

    # ──────────────────────────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────────────────────────

    def analyze(self) -> Dict[str, Any]:
        """Return full design data dict ready for test case generation."""
        document = self.file_data.get("document", {})
        features: List[dict] = []

        for page in document.get("children", []):
            page_name = page.get("name", "Page")
            for frame in page.get("children", []):
                feature = self._analyze_frame(frame, page_name)
                if feature:
                    features.append(feature)

        if not features:
            features.append({
                "name": self.file_data.get("name", self.release_name),
                "source": "figma_api",
                "type": "screen",
                "page_type": "unknown",
                "components": [],
                "text_content": [],
                "clickable_elements": [],
                "external_links": [],
                "flows": [],
                "validations": [],
                "states": [],
                "interactions": [],
                "raw_description": f"Figma file: {self.file_data.get('name', self.release_name)}",
            })

        return {
            "release_name": self.release_name,
            "release_dir":  "figma_api",
            "features":     features,
            "file_name":    self.file_data.get("name", ""),
            "page_count":   len(document.get("children", [])),
        }

    def summarize(self) -> str:
        """Return a human-readable summary of the design for use in prompts."""
        data = self.analyze()
        lines = [
            f"Figma File: {data['file_name']}",
            f"Release: {self.release_name}",
        ]
        for f in data["features"]:
            lines.append(f"\n## Screen: {f['name']} [{f.get('page_type', 'unknown').upper()} PAGE]")
            if f.get("text_content"):
                lines.append(f"  Text Content: {', '.join(f['text_content'][:10])}")
            if f.get("clickable_elements"):
                lines.append(f"  Clickable: {', '.join(f['clickable_elements'][:10])}")
            if f.get("external_links"):
                lines.append(f"  External Links: {', '.join(f['external_links'][:5])}")
            if f.get("states"):
                lines.append(f"  States: {', '.join(f['states'])}")
            if f.get("interactions"):
                lines.append(f"  Interactions: {len(f['interactions'])}")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # Frame analysis
    # ──────────────────────────────────────────────────────────────────────────

    def _analyze_frame(self, frame: Dict, page_name: str) -> Optional[Dict]:
        if not isinstance(frame, dict):
            return None
        if frame.get("type") not in ("FRAME", "COMPONENT", "GROUP", "SECTION", "COMPONENT_SET"):
            return None

        components        = self._collect_components(frame)
        states            = self._detect_states(frame)
        interactions      = self._extract_interactions(frame)
        text_content      = self._extract_text_content(frame)
        clickable_elems   = self._extract_clickable_elements(frame, interactions)
        external_links    = self._extract_external_links(frame, interactions)
        page_type         = self._detect_page_type(frame, components, text_content)
        flows             = self._infer_flows(frame, components, interactions, page_type, clickable_elems)
        validations       = self._infer_validations(components, page_type)
        ui_styles         = self._extract_ui_styles(frame)

        return {
            "name":               frame.get("name", "Screen"),
            "page":               page_name,
            "source":             f"figma_api/{page_name}",
            "type":               "screen",
            "page_type":          page_type,
            "components":         components,
            "text_content":       text_content,
            "clickable_elements": clickable_elems,
            "external_links":     external_links,
            "ui_styles":          ui_styles,
            "states":             states,
            "interactions":       interactions,
            "flows":              flows,
            "validations":        validations,
            "raw_description":    self._frame_to_text(
                frame, components, states, interactions,
                flows, text_content, clickable_elems, external_links, page_type,
                ui_styles
            ),
        }

    # ──────────────────────────────────────────────────────────────────────────
    # Page type detection
    # ──────────────────────────────────────────────────────────────────────────

    def _detect_page_type(
        self, frame: Dict, components: List[Dict], text_content: List[str]
    ) -> str:
        """
        Classify the screen type based on component names and visible text.
        Returns one of: landing, auth, form, dashboard, profile, listing,
                        detail, payment, navigation, or screen (fallback).
        """
        # Gather all text signals
        all_names  = " ".join(c["name"].lower() for c in components)
        all_text   = " ".join(t.lower() for t in text_content)
        all_signal = all_names + " " + all_text + " " + frame.get("name", "").lower()

        scores: Dict[str, int] = {pt: 0 for pt in _PAGE_TYPE_SIGNALS}
        for page_type, keywords in _PAGE_TYPE_SIGNALS.items():
            for kw in keywords:
                if kw in all_signal:
                    scores[page_type] += 1

        best = max(scores, key=lambda k: scores[k])
        return best if scores[best] > 0 else "screen"

    # ──────────────────────────────────────────────────────────────────────────
    # Text content extraction
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_text_content(self, node: Dict, depth: int = 0) -> List[str]:
        """Collect all visible text (TEXT nodes with characters) from the frame."""
        if depth > 10:
            return []
        result = []
        if node.get("type") == "TEXT":
            chars = (node.get("characters") or "").strip()
            if chars and len(chars) > 1:
                result.append(chars)
        for child in node.get("children", []):
            result.extend(self._extract_text_content(child, depth + 1))
        return result

    # ──────────────────────────────────────────────────────────────────────────
    # Clickable element extraction
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_clickable_elements(
        self, node: Dict, interactions: List[str], depth: int = 0
    ) -> List[str]:
        """
        Find interactive elements and return human-readable labels.

        Priority order for label resolution:
          1. Visible text from TEXT child nodes  (most accurate — what user sees)
          2. Component/Instance name from Figma  (meaningful, e.g. "Button/Primary")
          3. Humanized layer name                (fallback, strips prefixes like btn_)

        Node type priority:
          - INSTANCE / COMPONENT  → actual UI components (buttons, icons, chips)
          - TEXT                  → direct text nodes that are clickable
          - FRAME / GROUP         → layout wrappers, used only if they have interactions
            or match strong naming keywords (btn_, cta_, etc.)
        """
        if depth > 10:
            return []
        result = []
        node_type = node.get("type", "")
        name = node.get("name", "")
        name_lower = name.lower()

        # Check if this node has click/press prototype interactions
        node_interactions = node.get("interactions") or node.get("prototypeInteractions") or []
        has_click = any(
            (ix.get("trigger", {}) or {}).get("type", "") in ("ON_CLICK", "ON_PRESS")
            for ix in node_interactions
            if isinstance(ix, dict)
        )

        # Detect interactivity based on node type and naming
        if node_type in ("INSTANCE", "COMPONENT", "COMPONENT_SET"):
            # Always treat component instances as potential interactive elements
            # — these are actual UI components from the design system
            is_interactive = True
        elif node_type == "TEXT":
            # Text nodes are clickable if they have interactions or are named as links
            is_interactive = has_click or any(kw in name_lower for kw in ["link", "cta", "click"])
        else:
            # FRAME / GROUP / VECTOR etc. — only if they have interactions or strong keywords
            is_interactive = (
                has_click
                or any(kw in name_lower for kw in [
                    "button", "btn", "cta", "download", "action", "menu item", "chip", "badge"
                ])
            )

        if is_interactive and name and len(name) > 1:
            # Step 1: Try visible text from TEXT children (what user sees on screen)
            label = self._get_element_label(node)

            # Step 2: For INSTANCE nodes, use the component name if no text found
            if not label and node_type in ("INSTANCE", "COMPONENT"):
                component_name = (
                    node.get("componentProperties", {})
                    or node.get("mainComponent", {}).get("name", "")
                    or ""
                )
                if isinstance(component_name, str) and component_name:
                    label = self._humanize_layer_name(component_name)

            # Step 3: Humanize the layer name as last resort
            if not label:
                label = self._humanize_layer_name(name)

            # Skip generic auto-generated names like "Frame 47", "Group 12"
            if not re.match(r'^(Frame|Group|Layer|Rectangle|Vector|Ellipse)\s*\d+$', label, re.I):
                result.append(label)

        for child in node.get("children", []):
            result.extend(self._extract_clickable_elements(child, interactions, depth + 1))

        # Deduplicate while preserving order
        seen: set = set()
        deduped = []
        for item in result:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    def _get_element_label(self, node: Dict, depth: int = 0) -> Optional[str]:
        """Get the visible text label of an element (first TEXT child)."""
        if depth > 3:
            return None
        if node.get("type") == "TEXT":
            chars = (node.get("characters") or "").strip()
            return chars if chars else None
        for child in node.get("children", []):
            label = self._get_element_label(child, depth + 1)
            if label:
                return label
        return None

    @staticmethod
    def _humanize_layer_name(name: str) -> str:
        """
        Convert an internal Figma layer name into a human-readable element label.

        Examples:
          "btn_download_app"        → "Download App button"
          "icon_challan"            → "Challan icon"
          "nav/services"            → "Services nav link"
          "CTA - Get it on Google"  → "Get it on Google"
          "Frame 47"                → skipped (returned as-is only if nothing better)
          "ic_arrow_right"          → "Arrow Right icon"
        """
        # Strip common prefixes/suffixes used in Figma layer naming
        _STRIP_PREFIXES = ("btn_", "btn-", "button_", "button-", "ic_", "ic-",
                           "icon_", "icon-", "img_", "img-", "cta_", "cta-",
                           "nav_", "nav-", "link_", "lnk_", "tab_", "card_",
                           "chip_", "badge_", "label_", "txt_", "text_")
        _STRIP_SUFFIXES = ("_btn", "-btn", "_button", "-button", "_icon", "-icon",
                           "_cta", "-cta", "_link", "-link", "_active", "_default",
                           "_hover", "_pressed", "_disabled", "_selected")
        _TYPE_SUFFIXES = {
            "button": "button", "btn": "button",
            "icon": "icon", "ic": "icon",
            "link": "link", "nav": "nav link",
            "tab": "tab", "card": "card",
            "cta": "button", "download": "button",
        }

        raw = name.strip()

        # If it looks like a generic auto-name (Frame 47, Group 12), return as-is
        if re.match(r'^(Frame|Group|Layer|Rectangle|Vector|Ellipse|Polygon)\s*\d*$', raw, re.I):
            return raw

        # Strip known prefixes
        lower = raw.lower()
        cleaned = raw
        detected_type = ""
        for pfx in _STRIP_PREFIXES:
            if lower.startswith(pfx):
                cleaned = raw[len(pfx):]
                detected_type = _TYPE_SUFFIXES.get(pfx.strip("_-"), "")
                break

        # Strip known suffixes
        lower2 = cleaned.lower()
        for sfx in _STRIP_SUFFIXES:
            if lower2.endswith(sfx):
                cleaned = cleaned[: -len(sfx)]
                if not detected_type:
                    detected_type = _TYPE_SUFFIXES.get(sfx.strip("_-"), "")
                break

        # Replace separators with spaces and title-case
        cleaned = re.sub(r"[_\-/|]+", " ", cleaned).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)

        if not cleaned:
            return raw

        result = cleaned.title()
        if detected_type and detected_type.lower() not in result.lower():
            result = f"{result} {detected_type}"

        return result

    # ──────────────────────────────────────────────────────────────────────────
    # External link extraction
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_external_links(self, node: Dict, interactions: List[str]) -> List[str]:
        """Extract URLs from prototype interactions and text nodes."""
        links = []

        # From prototype interactions (already described as strings)
        for desc in interactions:
            if "open URL" in desc or "http" in desc:
                links.append(desc)

        # From TEXT node content that looks like URLs
        texts = self._extract_text_content(node)
        for t in texts:
            if "http" in t.lower() or "www." in t.lower() or "play.google" in t.lower() or "apps.apple" in t.lower():
                links.append(t[:120])

        # From link nodes that mention known stores/URLs
        all_names = self._collect_all_names(node)
        for name in all_names:
            n = name.lower()
            if "google play" in n or "app store" in n or "play store" in n:
                links.append(f"App download link: {name}")
            elif "appstore" in n or "playstore" in n:
                links.append(f"App download link: {name}")

        return list(dict.fromkeys(links))  # deduplicate, preserve order

    # ──────────────────────────────────────────────────────────────────────────
    # UI style extraction (typography, colors, spacing, border radius)
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_ui_styles(self, frame: Dict) -> List[str]:
        """
        Walk the frame tree and collect visual design properties:
          - Typography: font family, size, weight, color
          - Fill colors on buttons/frames/backgrounds
          - Border radius (cornerRadius)
          - Padding and spacing (for FRAME nodes)
          - Stroke / border colors
          - Opacity

        Returns a deduplicated list of human-readable style facts,
        e.g. ["Heading text: 'One Smart App' — 48px Inter Bold #FFFFFF",
               "Primary button background: #FF6600",
               "Card border radius: 12px"]
        """
        styles: List[str] = []
        self._walk_for_styles(frame, styles, depth=0)
        return list(dict.fromkeys(styles))  # deduplicate

    def _walk_for_styles(self, node: Dict, styles: List[str], depth: int = 0) -> None:
        if depth > 8 or not isinstance(node, dict):
            return

        node_type = node.get("type", "")
        name      = node.get("name", "unnamed")

        # ── Typography (TEXT nodes) ───────────────────────────────────
        if node_type == "TEXT":
            chars   = (node.get("characters") or "").strip()[:60]
            style   = node.get("style", {})
            size    = style.get("fontSize")
            family  = style.get("fontFamily", "")
            weight  = style.get("fontWeight")
            italic  = style.get("italic", False)
            align   = style.get("textAlignHorizontal", "")
            ls      = style.get("letterSpacing")
            lh      = style.get("lineHeightPx")

            fills   = node.get("fills", [])
            color   = self._first_solid_hex(fills)

            parts = []
            if family:
                parts.append(family)
            if weight:
                parts.append(f"weight {weight}")
            if italic:
                parts.append("italic")
            if size:
                parts.append(f"{size}px")
            if color:
                parts.append(color)
            if align and align != "LEFT":
                parts.append(f"align:{align}")
            if ls:
                parts.append(f"letter-spacing:{round(ls, 1)}px")
            if lh:
                parts.append(f"line-height:{round(lh, 1)}px")

            if parts and chars:
                styles.append(f'Text "{chars}" — {", ".join(parts)}')
            elif parts and name:
                styles.append(f'Text layer "{name}" — {", ".join(parts)}')

        # ── Fills (background / solid color on frames, rectangles, etc.) ─
        elif node_type in ("FRAME", "RECTANGLE", "COMPONENT", "INSTANCE", "VECTOR", "ELLIPSE"):
            fills  = node.get("fills", [])
            color  = self._first_solid_hex(fills)
            radius = node.get("cornerRadius") or node.get("rectangleCornerRadii")
            bounds = node.get("absoluteBoundingBox", {})
            w      = bounds.get("width")
            h      = bounds.get("height")
            pad_l  = node.get("paddingLeft")
            pad_r  = node.get("paddingRight")
            pad_t  = node.get("paddingTop")
            pad_b  = node.get("paddingBottom")
            gap    = node.get("itemSpacing")
            stroke = self._first_solid_hex(node.get("strokes", []))
            op     = node.get("opacity")

            parts = []
            if color:
                parts.append(f"fill {color}")
            if stroke:
                stroke_w = (node.get("strokeWeight") or 1)
                parts.append(f"border {stroke_w}px {stroke}")
            if radius:
                if isinstance(radius, list):
                    parts.append(f"border-radius {radius[0]}/{radius[1]}/{radius[2]}/{radius[3]}px")
                else:
                    parts.append(f"border-radius {radius}px")
            if w and h:
                parts.append(f"size {round(w)}×{round(h)}px")
            if pad_l is not None or pad_t is not None:
                pads = f"{pad_t or 0}/{pad_r or 0}/{pad_b or 0}/{pad_l or 0}"
                parts.append(f"padding {pads}px")
            if gap:
                parts.append(f"gap {gap}px")
            if op is not None and op < 1.0:
                parts.append(f"opacity {round(op * 100)}%")

            if parts and name and name not in ("Frame", "Group", "Rectangle", "Vector"):
                styles.append(f'"{name}" — {", ".join(parts)}')

        # ── Effects (shadows, blurs) ──────────────────────────────────
        effects = node.get("effects", [])
        for eff in effects:
            eff_type = eff.get("type", "")
            if eff_type == "DROP_SHADOW" and eff.get("visible", True):
                c    = eff.get("color", {})
                hex_ = self._rgba_to_hex(c)
                x    = eff.get("offset", {}).get("x", 0)
                y    = eff.get("offset", {}).get("y", 0)
                r    = eff.get("radius", 0)
                styles.append(f'"{name}" — drop-shadow {x}px {y}px {r}px {hex_}')
            elif eff_type in ("LAYER_BLUR", "BACKGROUND_BLUR") and eff.get("visible", True):
                r = eff.get("radius", 0)
                styles.append(f'"{name}" — blur {r}px')

        for child in node.get("children", []):
            self._walk_for_styles(child, styles, depth + 1)

    @staticmethod
    def _first_solid_hex(fills: List[Dict]) -> Optional[str]:
        """Return hex color of the first SOLID fill, or None."""
        for fill in fills:
            if fill.get("type") == "SOLID" and fill.get("visible", True):
                return FigmaAnalyzer._rgba_to_hex(fill.get("color", {}))
        return None

    @staticmethod
    def _rgba_to_hex(color: Dict) -> str:
        """Convert Figma RGBA (0-1 floats) to #RRGGBB hex string."""
        r = int(round(color.get("r", 0) * 255))
        g = int(round(color.get("g", 0) * 255))
        b = int(round(color.get("b", 0) * 255))
        return f"#{r:02X}{g:02X}{b:02X}"

    # ──────────────────────────────────────────────────────────────────────────
    # Component collection
    # ──────────────────────────────────────────────────────────────────────────

    def _collect_components(self, node: Dict, depth: int = 0) -> List[Dict]:
        if depth > 8:
            return []
        result: List[Dict] = []
        node_type = node.get("type", "")
        name = node.get("name", "")

        if node_type not in ("DOCUMENT", "PAGE", "CANVAS") and name:
            state = self._node_state_label(name)
            comp: Dict[str, Any] = {
                "name":           name,
                "type":           node_type,
                "visible":        node.get("visible", True),
                "characters":     node.get("characters", ""),
                "children_count": len(node.get("children", [])),
            }
            if state:
                comp["state"] = state
            variant = node.get("componentProperties") or node.get("variantProperties")
            if variant:
                comp["variants"] = {
                    k: v.get("value", v) if isinstance(v, dict) else v
                    for k, v in variant.items()
                }
            result.append(comp)

        for child in node.get("children", []):
            result.extend(self._collect_components(child, depth + 1))
        return result

    # ──────────────────────────────────────────────────────────────────────────
    # State detection
    # ──────────────────────────────────────────────────────────────────────────

    def _detect_states(self, frame: Dict) -> List[str]:
        found: List[str] = []
        all_names = self._collect_all_names(frame)
        seen: set = set()
        for name in all_names:
            low = name.lower()
            for keyword, label in _STATE_KEYWORDS.items():
                if keyword in low and label not in seen:
                    found.append(label)
                    seen.add(label)
        return found

    def _collect_all_names(self, node: Dict, depth: int = 0) -> List[str]:
        if depth > 8:
            return []
        names = []
        if node.get("name"):
            names.append(node["name"])
        for child in node.get("children", []):
            names.extend(self._collect_all_names(child, depth + 1))
        return names

    @staticmethod
    def _node_state_label(name: str) -> Optional[str]:
        low = name.lower()
        for keyword, label in _STATE_KEYWORDS.items():
            if keyword in low:
                return label
        return None

    # ──────────────────────────────────────────────────────────────────────────
    # Interaction / prototype link extraction
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_interactions(self, node: Dict, depth: int = 0) -> List[str]:
        if depth > 8:
            return []
        result: List[str] = []
        interactions = node.get("interactions") or node.get("prototypeInteractions") or []
        node_name = node.get("name", "element")

        for ix in interactions:
            desc = self._describe_interaction(ix, node_name)
            if desc:
                result.append(desc)

        for child in node.get("children", []):
            result.extend(self._extract_interactions(child, depth + 1))
        return result

    def _describe_interaction(self, ix: Dict, node_name: str) -> Optional[str]:
        trigger = ix.get("trigger", {})
        action  = ix.get("actions") or ix.get("action") or {}
        actions = action if isinstance(action, list) else [action]

        trigger_type  = trigger.get("type", "") if isinstance(trigger, dict) else str(trigger)
        trigger_label = _TRIGGER_LABELS.get(trigger_type, trigger_type.lower().replace("_", " "))

        descriptions = []
        for act in actions:
            if not isinstance(act, dict):
                continue
            action_type  = act.get("type", "")
            action_label = _ACTION_LABELS.get(action_type, action_type.lower())
            dest_id      = act.get("destinationId") or act.get("nodeID") or act.get("id")
            dest_name    = ""
            if dest_id and dest_id in self._node_index:
                dest_name = self._node_index[dest_id].get("name", dest_id)
            elif dest_id:
                dest_name = dest_id
            url = act.get("url", "")
            if url:
                descriptions.append(f'"{node_name}" {trigger_label} → {action_label} "{url}"')
            elif dest_name:
                descriptions.append(f'"{node_name}" {trigger_label} → {action_label} "{dest_name}"')
            else:
                descriptions.append(f'"{node_name}" {trigger_label} → {action_label}')

        return "; ".join(descriptions) if descriptions else None

    # ──────────────────────────────────────────────────────────────────────────
    # Flow / validation inference
    # ──────────────────────────────────────────────────────────────────────────

    def _infer_flows(
        self,
        frame: Dict,
        components: List[Dict],
        interactions: List[str],
        page_type: str,
        clickable_elements: List[str],
    ) -> List[str]:
        flows = list(interactions)
        frame_name   = frame.get("name", "screen")
        names_lower  = [c["name"].lower() for c in components]

        # Page-type specific flows
        if page_type == "landing":
            flows.append(f"User views the {frame_name} marketing page")
            if any("nav" in n or "menu" in n or "header" in n for n in names_lower):
                flows.append(f"User clicks navigation menu items on {frame_name}")
            if any("download" in n or "app store" in n or "google play" in n or "get it on" in n for n in names_lower):
                flows.append(f"User taps 'Download App' / 'Get it on Google Play' / 'App Store' button")
            if clickable_elements:
                flows.append(f"User interacts with CTA buttons: {', '.join(clickable_elements[:5])}")
            flows.append(f"User scrolls through all sections of {frame_name}")
            flows.append(f"User views feature highlights and marketing content")

        elif page_type == "auth":
            flows.append(f"User completes {frame_name} flow successfully")
            flows.append(f"User submits form with invalid data and sees error messages")
            flows.append(f"User navigates between auth screens (login ↔ signup)")

        elif page_type == "form":
            flows.append(f"User fills and submits the form on {frame_name}")
            flows.append(f"User submits form with missing required fields")
            flows.append(f"User submits form with invalid data formats")

        elif page_type == "dashboard":
            flows.append(f"User views statistics and data on {frame_name}")
            flows.append(f"User navigates to sub-sections from {frame_name}")

        elif page_type == "listing":
            flows.append(f"User browses list items on {frame_name}")
            flows.append(f"User applies filters and sorting on {frame_name}")
            flows.append(f"User taps a list item to view details")

        elif page_type == "payment":
            flows.append(f"User completes payment on {frame_name}")
            flows.append(f"User enters invalid payment details")
            flows.append(f"User cancels payment and returns to previous screen")

        # Generic flows (always)
        if any("button" in n or "btn" in n or "cta" in n for n in names_lower):
            flows.append(f"User taps action buttons on {frame_name}")
        if any("input" in n or "field" in n or "textfield" in n for n in names_lower):
            flows.append(f"User fills in form fields on {frame_name}")
        if any("modal" in n or "dialog" in n or "sheet" in n or "popup" in n for n in names_lower):
            flows.append(f"User interacts with modal/dialog on {frame_name}")
        if any("back" in n or "close" in n or "cancel" in n for n in names_lower):
            flows.append(f"User dismisses or navigates back on {frame_name}")

        return flows

    def _infer_validations(self, components: List[Dict], page_type: str = "screen") -> List[str]:
        seen: List[str] = []

        def add(v: str) -> None:
            if v not in seen:
                seen.append(v)

        # Landing pages have specific link/content validations
        if page_type == "landing":
            add("All navigation links must be clickable and navigate to correct sections or pages")
            add("CTA buttons must be clickable and open correct destination (App Store / Google Play / internal page)")
            add("External links must open in a new browser tab")
            add("All images, icons and mockups must load without broken state")
            add("Page must be scrollable and all sections must be fully visible")
            add("Page content must render correctly on desktop and mobile viewports")
            return seen

        for comp in components:
            n     = comp["name"].lower()
            chars = (comp.get("characters") or "").lower()
            combined = n + " " + chars

            if "email" in combined:
                add("Email must be valid format (user@domain.tld)")
            if "password" in combined:
                add("Password must meet minimum length and complexity requirements")
                add("Password confirmation must match password")
            if "phone" in combined or "mobile" in combined:
                add("Phone number must be valid format for the selected country code")
            if "required" in combined or "mandatory" in combined or "*" in chars:
                add("Required fields must not be empty before submission")
            if "date" in combined or "dob" in combined:
                add("Date must be a valid calendar date")
            if "card" in combined or "credit" in combined or "debit" in combined:
                add("Card number must be 16 digits; expiry must be future date; CVV required")
            if "otp" in combined or "pin" in combined:
                add("OTP/PIN must be numeric and correct length")
            if "amount" in combined or "price" in combined:
                add("Amount must be a positive number; no negative or zero values")
            if "name" in combined and ("first" in combined or "last" in combined or "full" in combined):
                add("Name fields must not contain numbers or special characters")

        return seen

    # ──────────────────────────────────────────────────────────────────────────
    # Text representation for prompt
    # ──────────────────────────────────────────────────────────────────────────

    def _extract_sections(self, frame: Dict) -> List[Dict]:
        """
        Extract named top-level sections from a frame.
        Looks at direct FRAME/GROUP/SECTION children and treats named ones as sections.
        For each section, extracts its text content and clickable elements.
        """
        sections = []
        for child in frame.get("children", []):
            if not isinstance(child, dict):
                continue
            child_type = child.get("type", "")
            if child_type not in ("FRAME", "GROUP", "SECTION", "COMPONENT", "COMPONENT_SET"):
                continue
            name = child.get("name", "").strip()
            if not name or len(name) < 2:
                continue
            # Skip very generic layer names
            if name.lower() in ("frame", "group", "layer", "div", "container", "wrapper"):
                continue

            texts    = self._extract_text_content(child)
            clicks   = self._extract_clickable_elements(child, [])
            # Count immediate FRAME/COMPONENT children as card-like items
            sub_items = [
                c for c in child.get("children", [])
                if isinstance(c, dict) and c.get("type") in ("FRAME", "COMPONENT", "GROUP")
            ]

            section: Dict[str, Any] = {"name": name}
            if texts:
                section["text"] = texts[:15]
            if clicks:
                section["clickable"] = clicks[:10]
            if len(sub_items) > 1:
                section["item_count"] = len(sub_items)
            sections.append(section)

        return sections

    def _frame_to_text(
        self,
        frame: Dict,
        components: List[Dict],
        states: List[str],
        interactions: List[str],
        flows: List[str],
        text_content: List[str],
        clickable_elements: List[str],
        external_links: List[str],
        page_type: str,
        ui_styles: Optional[List[str]] = None,
    ) -> str:
        lines = [
            f"Screen: {frame.get('name', 'Unknown')}",
            f"Page Type: {page_type.upper()}",
        ]

        # Section-level breakdown (for landing/dashboard/listing pages)
        sections = self._extract_sections(frame)
        if sections:
            lines.append(f"\nPage Sections ({len(sections)}):")
            for sec in sections:
                lines.append(f"\n  [SECTION] {sec['name']}")
                if sec.get("item_count"):
                    lines.append(f"    Cards/Items: {sec['item_count']} items")
                if sec.get("text"):
                    for t in sec["text"][:8]:
                        lines.append(f'    Text: "{t[:100]}"')
                if sec.get("clickable"):
                    for c in sec["clickable"][:5]:
                        lines.append(f"    CTA/Button: {c}")

        if text_content:
            lines.append(f"\nAll Visible Text ({len(text_content)} items):")
            for t in text_content[:30]:
                lines.append(f'  - "{t[:120]}"')

        if clickable_elements:
            lines.append(f"\nClickable / Interactive Elements ({len(clickable_elements)}):")
            for el in clickable_elements[:30]:
                lines.append(f"  - {el}")

        if external_links:
            lines.append(f"\nExternal Links / Downloads:")
            for lnk in external_links[:10]:
                lines.append(f"  - {lnk}")

        if ui_styles:
            lines.append(f"\nUI Design Styles (typography, colors, spacing):")
            for s in ui_styles[:60]:
                lines.append(f"  - {s}")

        if states:
            lines.append(f"\nDesign States: {', '.join(states)}")

        if components:
            lines.append(f"\nUI Components ({len(components)}):")
            for comp in components[:50]:
                line = f"  - [{comp['type']}] {comp['name']}"
                if comp.get("characters"):
                    line += f': "{comp["characters"][:100]}"'
                if comp.get("state"):
                    line += f"  ← {comp['state']}"
                if comp.get("variants"):
                    vstr = ", ".join(f"{k}={v}" for k, v in list(comp["variants"].items())[:3])
                    line += f"  (variants: {vstr})"
                lines.append(line)

        if interactions:
            lines.append(f"\nPrototype Interactions:")
            for ix in interactions[:30]:
                lines.append(f"  - {ix}")

        if flows:
            inferred = [f for f in flows if f not in interactions]
            if inferred:
                lines.append(f"\nInferred Flows:")
                for fl in inferred[:20]:
                    lines.append(f"  - {fl}")

        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # Node index
    # ──────────────────────────────────────────────────────────────────────────

    def _build_node_index(self, node: Dict, depth: int = 0) -> None:
        if depth > 12 or not isinstance(node, dict):
            return
        node_id = node.get("id")
        if node_id:
            self._node_index[node_id] = node
        for child in node.get("children", []):
            self._build_node_index(child, depth + 1)
