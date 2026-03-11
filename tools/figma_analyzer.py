"""
FigmaAnalyzer — deep analysis of a Figma document.

Extracts:
  - Screen hierarchy and component tree
  - Prototype interaction / navigation links
  - Component variants and states (hover, pressed, error, disabled, loading, empty)
  - Inferred user flows and validation rules
  - Design intent context for richer test case generation

Works on data from FigmaAPIClient.get_file() or any Figma REST-API document dict.
"""

import re
from typing import Any, Dict, List, Optional, Tuple


# ──────────────────────────────────────────────────────────────────────────────
# State keywords used to infer component states from layer names
# ──────────────────────────────────────────────────────────────────────────────
_STATE_KEYWORDS: Dict[str, str] = {
    "error":     "Error state",
    "disabled":  "Disabled state",
    "loading":   "Loading / skeleton state",
    "empty":     "Empty / zero-data state",
    "success":   "Success / confirmation state",
    "hover":     "Hover state",
    "pressed":   "Pressed / active state",
    "focus":     "Focused input state",
    "active":    "Active / selected state",
    "inactive":  "Inactive / deselected state",
    "checked":   "Checked state",
    "unchecked": "Unchecked state",
    "selected":  "Selected state",
    "warning":   "Warning state",
    "skeleton":  "Skeleton loading state",
    "placeholder": "Placeholder / empty field state",
}

# ──────────────────────────────────────────────────────────────────────────────
# Interaction trigger / action type mappings (Figma prototype JSON keys)
# ──────────────────────────────────────────────────────────────────────────────
_TRIGGER_LABELS: Dict[str, str] = {
    "ON_CLICK":       "on tap/click",
    "ON_HOVER":       "on hover",
    "ON_PRESS":       "on long-press",
    "ON_DRAG":        "on drag",
    "ON_KEY_DOWN":    "on key press",
    "AFTER_TIMEOUT":  "after timeout",
    "MOUSE_ENTER":    "on mouse enter",
    "MOUSE_LEAVE":    "on mouse leave",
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
        """Return full design data dict (same shape as FigmaAPIClient.extract_design_data)."""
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
                "components": [],
                "flows": [],
                "validations": [],
                "states": [],
                "interactions": [],
                "raw_description": f"Figma file: {self.file_data.get('name', self.release_name)}",
            })

        return {
            "release_name": self.release_name,
            "release_dir": "figma_api",
            "features": features,
            "file_name": self.file_data.get("name", ""),
            "page_count": len(document.get("children", [])),
        }

    def summarize(self) -> str:
        """Return a human-readable summary of the design for use in prompts."""
        data = self.analyze()
        lines = [
            f"Figma File: {data['file_name']}",
            f"Release: {self.release_name}",
            f"Pages: {data['page_count']}",
            f"Screens/Frames: {len(data['features'])}",
            "",
        ]
        for f in data["features"]:
            lines.append(f"## Screen: {f['name']} (page: {f.get('page', '')})")
            comps = f.get("components", [])
            if comps:
                lines.append(f"  Components ({len(comps)}):")
                for c in comps[:30]:
                    line = f"    - [{c['type']}] {c['name']}"
                    if c.get("characters"):
                        line += f': "{c["characters"][:80]}"'
                    if c.get("state"):
                        line += f"  ← {c['state']}"
                    lines.append(line)
            states = f.get("states", [])
            if states:
                lines.append(f"  States detected: {', '.join(states)}")
            interactions = f.get("interactions", [])
            if interactions:
                lines.append(f"  Interactions:")
                for i in interactions[:20]:
                    lines.append(f"    - {i}")
            flows = f.get("flows", [])
            if flows:
                lines.append(f"  Inferred flows:")
                for fl in flows:
                    lines.append(f"    - {fl}")
            validations = f.get("validations", [])
            if validations:
                lines.append(f"  Validation rules:")
                for v in validations:
                    lines.append(f"    - {v}")
            lines.append("")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # Frame analysis
    # ──────────────────────────────────────────────────────────────────────────

    def _analyze_frame(self, frame: Dict, page_name: str) -> Optional[Dict]:
        if not isinstance(frame, dict):
            return None
        if frame.get("type") not in ("FRAME", "COMPONENT", "GROUP", "SECTION", "COMPONENT_SET"):
            return None

        components = self._collect_components(frame)
        states = self._detect_states(frame)
        interactions = self._extract_interactions(frame)
        flows = self._infer_flows(frame, components, interactions)
        validations = self._infer_validations(components)

        return {
            "name": frame.get("name", "Screen"),
            "page": page_name,
            "source": f"figma_api/{page_name}",
            "type": "screen",
            "components": components,
            "states": states,
            "interactions": interactions,
            "flows": flows,
            "validations": validations,
            "raw_description": self._frame_to_text(frame, components, states, interactions, flows),
        }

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
                "name": name,
                "type": node_type,
                "visible": node.get("visible", True),
                "characters": node.get("characters", ""),
                "children_count": len(node.get("children", [])),
            }
            if state:
                comp["state"] = state
            # Extract variant properties
            variant = node.get("componentProperties") or node.get("variantProperties")
            if variant:
                comp["variants"] = {k: v.get("value", v) if isinstance(v, dict) else v
                                    for k, v in variant.items()}
            result.append(comp)

        for child in node.get("children", []):
            result.extend(self._collect_components(child, depth + 1))
        return result

    # ──────────────────────────────────────────────────────────────────────────
    # State detection
    # ──────────────────────────────────────────────────────────────────────────

    def _detect_states(self, frame: Dict) -> List[str]:
        """Detect design states present in this frame from layer names."""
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
        """Walk the node tree and collect prototype interaction descriptions."""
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
        action = ix.get("actions") or ix.get("action") or {}

        # Handle both list and single action formats
        actions = action if isinstance(action, list) else [action]

        trigger_type = trigger.get("type", "") if isinstance(trigger, dict) else str(trigger)
        trigger_label = _TRIGGER_LABELS.get(trigger_type, trigger_type.lower().replace("_", " "))

        descriptions = []
        for act in actions:
            if not isinstance(act, dict):
                continue
            action_type = act.get("type", "")
            action_label = _ACTION_LABELS.get(action_type, action_type.lower())

            dest_id = act.get("destinationId") or act.get("nodeID") or act.get("id")
            dest_name = ""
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
    ) -> List[str]:
        flows = list(interactions)  # prototype links are real flows
        frame_name = frame.get("name", "screen")
        names_lower = [c["name"].lower() for c in components]

        if any("button" in n or "btn" in n or "cta" in n for n in names_lower):
            flows.append(f"User taps action buttons on {frame_name}")
        if any("input" in n or "field" in n or "textfield" in n or "text field" in n for n in names_lower):
            flows.append(f"User fills in form fields on {frame_name}")
        if any("nav" in n or "tab bar" in n or "bottom bar" in n or "menu" in n for n in names_lower):
            flows.append(f"User navigates via navigation elements on {frame_name}")
        if any("search" in n for n in names_lower):
            flows.append(f"User searches on {frame_name}")
        if any("scroll" in n or "list" in n or "feed" in n for n in names_lower):
            flows.append(f"User scrolls content on {frame_name}")
        if any("modal" in n or "dialog" in n or "sheet" in n or "popup" in n for n in names_lower):
            flows.append(f"User interacts with modal/dialog on {frame_name}")
        if any("card" in n for n in names_lower):
            flows.append(f"User taps a card item on {frame_name}")
        if any("back" in n or "close" in n or "cancel" in n for n in names_lower):
            flows.append(f"User dismisses or navigates back on {frame_name}")

        return flows

    @staticmethod
    def _infer_validations(components: List[Dict]) -> List[str]:
        seen: List[str] = []

        def add(v: str) -> None:
            if v not in seen:
                seen.append(v)

        for comp in components:
            n = comp["name"].lower()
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
            if "date" in combined or "dob" in combined or "birthday" in combined:
                add("Date must be a valid calendar date")
            if "card" in combined or "credit" in combined or "debit" in combined:
                add("Card number must be 16 digits; expiry must be future date; CVV required")
            if "url" in combined or "website" in combined or "link" in combined:
                add("URL must be a valid https:// address")
            if "zip" in combined or "postcode" in combined or "postal" in combined:
                add("Postal/ZIP code must match country-specific format")
            if "otp" in combined or "pin" in combined or "code" in combined:
                add("OTP/PIN must be numeric and correct length")
            if "amount" in combined or "price" in combined or "cost" in combined:
                add("Amount must be a positive number; no negative or zero values")
            if "name" in combined and ("first" in combined or "last" in combined or "full" in combined):
                add("Name fields must not contain numbers or special characters")

        return seen

    # ──────────────────────────────────────────────────────────────────────────
    # Text representation
    # ──────────────────────────────────────────────────────────────────────────

    def _frame_to_text(
        self,
        frame: Dict,
        components: List[Dict],
        states: List[str],
        interactions: List[str],
        flows: List[str],
    ) -> str:
        lines = [f"Screen: {frame.get('name', 'Unknown')}"]

        if states:
            lines.append(f"\nDesign States: {', '.join(states)}")

        if components:
            lines.append(f"\nUI Components ({len(components)}):")
            for comp in components[:60]:
                line = f"  - [{comp['type']}] {comp['name']}"
                if comp.get("characters"):
                    line += f': "{comp["characters"][:100]}"'
                if comp.get("state"):
                    line += f"  ← {comp['state']}"
                if comp.get("variants"):
                    variants_str = ", ".join(f"{k}={v}" for k, v in list(comp["variants"].items())[:3])
                    line += f"  (variants: {variants_str})"
                lines.append(line)

        if interactions:
            lines.append(f"\nPrototype Interactions:")
            for ix in interactions[:30]:
                lines.append(f"  - {ix}")

        if flows:
            inferred = [f for f in flows if f not in interactions]
            if inferred:
                lines.append(f"\nInferred Flows:")
                for fl in inferred[:15]:
                    lines.append(f"  - {fl}")

        return "\n".join(lines)

    # ──────────────────────────────────────────────────────────────────────────
    # Node index (id → node) for resolving destination names in interactions
    # ──────────────────────────────────────────────────────────────────────────

    def _build_node_index(self, node: Dict, depth: int = 0) -> None:
        if depth > 12 or not isinstance(node, dict):
            return
        node_id = node.get("id")
        if node_id:
            self._node_index[node_id] = node
        for child in node.get("children", []):
            self._build_node_index(child, depth + 1)
