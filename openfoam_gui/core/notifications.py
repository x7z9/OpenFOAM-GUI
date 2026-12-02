"""In-app notification centre with honest, actionable messages.

What this is
------------
A small, dependency-free notification bus plus a persisted history. The app has
long-running work (OpenFOAM provisioning, solver runs, WSL repair) where a user
who looks away needs to come back to *what happened*, not to a status line that
has already scrolled past.

Design rules
------------
* **Never a dead end.** A notification can carry an *action* (a callable + a
  label). "OpenFOAM install failed" must offer "Open the log", not just inform.
* **Never a lie.** Levels are ``info``/``success``/``warning``/``error`` and the
  caller chooses from measured facts. Nothing here upgrades a message.
* **Never lost.** History is capped but persisted to the config directory, so
  the last -say- 100 notifications survive a restart. Writes are atomic and
  failures are swallowed: notification storage must never take the app down.
* **Never noisy.** Repeats of the same title+level collapse into a counter
  instead of stacking up (a solver that logs the same warning 200 times should
  be one entry saying "×200").

The module has no Qt imports so it is unit-testable headlessly; the UI layer
subscribes and renders.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

INFO = "info"
SUCCESS = "success"
WARNING = "warning"
ERROR = "error"

LEVELS = (INFO, SUCCESS, WARNING, ERROR)
MAX_ITEMS = 100
MAX_AGE_DAYS = 30


@dataclass
class Notification:
    """One user-facing event."""

    title: str
    body: str = ""
    level: str = INFO
    source: str = ""  # e.g. "environment", "run", "wsl"
    action_label: str = ""
    created: float = field(default_factory=time.time)
    count: int = 1
    read: bool = False
    _action: Callable[[], None] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.level not in LEVELS:
            raise ValueError(f"unknown notification level {self.level!r}")

    @property
    def identity(self) -> tuple[str, str, str]:
        """Collapse key: same title+level+source is the same event repeated."""
        return (self.title, self.level, self.source)

    @property
    def has_action(self) -> bool:
        return callable(self._action) and bool(self.action_label)

    def trigger(self) -> bool:
        """Run the attached action, if any. Returns True when it ran."""
        if self.has_action:
            self._action()  # type: ignore[misc]
            return True
        return False

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "body": self.body,
            "level": self.level,
            "source": self.source,
            "action_label": self.action_label,
            "created": self.created,
            "count": self.count,
            "read": self.read,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> Notification:
        return cls(
            title=str(raw.get("title", ""))[:300],
            body=str(raw.get("body", ""))[:4000],
            level=raw.get("level") if raw.get("level") in LEVELS else INFO,
            source=str(raw.get("source", ""))[:60],
            action_label=str(raw.get("action_label", ""))[:80],
            created=float(raw.get("created", time.time())),
            count=max(1, int(raw.get("count", 1))),
            read=bool(raw.get("read", False)),
        )


def history_path() -> Path | None:
    """Where the history lives, or None when the config dir is unusable."""
    try:
        from openfoam_gui.core.settings import config_dir

        path = config_dir() / "notifications.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        return None


class NotificationCenter:
    """Ordered, de-duplicated notification store with optional persistence."""

    def __init__(self, path: Path | None = None, persist: bool = True):
        self._items: list[Notification] = []
        self._listeners: list[Callable[[Notification], None]] = []
        self._path = path
        self._persist = persist
        self._loaded = False

    # ------------------------------------------------------------- lifecycle
    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        path = self._path
        if path is None or not self._persist:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        items = raw.get("items") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return
        cutoff = time.time() - MAX_AGE_DAYS * 86400
        self._items = [
            n for n in (Notification.from_dict(i) for i in items if isinstance(i, dict))
            if n.created >= cutoff
        ][-MAX_ITEMS:]

    def save(self) -> None:
        if self._path is None or not self._persist:
            return
        payload = {"version": 1, "items": [n.as_dict() for n in self._items]}
        path = Path(self._path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Atomic write: a crash mid-write must not corrupt the history.
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=str(path.parent), delete=False, suffix=".tmp"
            ) as handle:
                json.dump(payload, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
                tmp = handle.name
            os.replace(tmp, path)
        except OSError:
            pass  # storage must never break the app

    # --------------------------------------------------------------- publish
    def subscribe(self, listener: Callable[[Notification], None]) -> Callable[[], None]:
        """Register a listener; returns an unsubscribe callable."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def notify(
        self,
        title: str,
        body: str = "",
        level: str = INFO,
        source: str = "",
        action_label: str = "",
        action: Callable[[], None] | None = None,
        *,
        collapse: bool = True,
        save: bool = True,
    ) -> Notification:
        item = Notification(
            title=title, body=body, level=level, source=source,
            action_label=action_label if action is not None else "",
            _action=action,
        )
        if collapse:
            for existing in reversed(self._items):
                if existing.identity == item.identity:
                    existing.count += 1
                    existing.created = item.created
                    existing.read = False
                    if item.body:
                        existing.body = item.body
                    if item.has_action:
                        existing.action_label = item.action_label
                        existing._action = item._action
                    self._emit(existing)
                    if save:
                        self.save()
                    return existing
        self._items.append(item)
        # Drop the oldest beyond the cap, keeping unread ones preferentially.
        while len(self._items) > MAX_ITEMS:
            for index, candidate in enumerate(self._items):
                if candidate.read:
                    del self._items[index]
                    break
            else:
                self._items.pop(0)
        self._emit(item)
        if save:
            self.save()
        return item

    def _emit(self, item: Notification) -> None:
        for listener in list(self._listeners):
            # One misbehaving subscriber must never suppress the others; the
            # notification itself is already stored and persisted.
            with contextlib.suppress(Exception):
                listener(item)

    # ----------------------------------------------------------------- access
    @property
    def items(self) -> list[Notification]:
        """Newest first."""
        return list(reversed(self._items))

    def unread_count(self) -> int:
        return sum(1 for n in self._items if not n.read)

    def unread_by_level(self) -> dict[str, int]:
        counts = dict.fromkeys(LEVELS, 0)
        for n in self._items:
            if not n.read:
                counts[n.level] += 1
        return counts

    def latest(self) -> Notification | None:
        return self._items[-1] if self._items else None

    def mark_all_read(self, save: bool = True) -> None:
        for n in self._items:
            n.read = True
        if save:
            self.save()

    def clear(self, save: bool = True) -> None:
        self._items.clear()
        if save:
            self.save()

    def __len__(self) -> int:
        return len(self._items)


__all__ = [
    "ERROR",
    "INFO",
    "LEVELS",
    "MAX_ITEMS",
    "SUCCESS",
    "WARNING",
    "Notification",
    "NotificationCenter",
    "history_path",
]
