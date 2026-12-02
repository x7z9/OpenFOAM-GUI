"""Header runtime badge: three honest states, no premature verdicts.

Kept Qt-free so the state mapping is unit-testable on hosts without a display
library stack (this is why it lives outside ``main_window``).
"""

from __future__ import annotations

BADGE_CHECKING_TEXT = "● checking v14 runtime…"

BADGE_TEXT = {
    "checking": BADGE_CHECKING_TEXT,
    "ready": "● Foundation v14 ready",
    "missing": "● v14 not detected",
}

BADGE_STYLES = {
    "checking": (
        "background:#ecfeff; border:1px solid #a5f3fc; border-radius:12px;"
        "padding: 4px 12px; color:#155e75; font-weight:650; font-size:12px;"
    ),
    "ready": (
        "background:#ecfdf5; border:1px solid #a7f3d0; border-radius:12px;"
        "padding: 4px 12px; color:#047857; font-weight:650; font-size:12px;"
    ),
    "missing": (
        "background:#fef2f2; border:1px solid #fecaca; border-radius:12px;"
        "padding: 4px 12px; color:#b91c1c; font-weight:650; font-size:12px;"
    ),
}


def badge_state(ready: bool, detection) -> str:
    """Map app state to a badge state: checking / ready / missing.

    ``checking`` is the honest default before any probe result exists — the old
    badge said "not verified" from the very first frame, which read as if a
    working OpenFOAM installation were broken.
    """
    if ready:
        return "ready"
    if detection is None:
        return "checking"
    return "missing"


__all__ = ["BADGE_STYLES", "BADGE_TEXT", "BADGE_CHECKING_TEXT", "badge_state"]
