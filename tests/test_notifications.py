"""Tests for the notification centre (data + persistence rules)."""

from __future__ import annotations

import json
import time

import pytest

from openfoam_gui.core.notifications import (
    ERROR,
    INFO,
    SUCCESS,
    WARNING,
    Notification,
    NotificationCenter,
)


@pytest.fixture()
def center(tmp_path):
    return NotificationCenter(tmp_path / "notes.json", persist=True)


def test_new_center_is_empty(center):
    assert len(center) == 0
    assert center.unread_count() == 0
    assert center.latest() is None


def test_notify_publishes_newest_first(center):
    center.notify("first", level=INFO)
    center.notify("second", level=SUCCESS)
    titles = [n.title for n in center.items]
    assert titles == ["second", "first"]
    assert center.unread_count() == 2


def test_repeated_event_collapses_into_a_counter(center):
    """A solver logging the same warning 50 times is one entry, not 50."""
    for _ in range(50):
        center.notify("Convergence stalled", level=WARNING, source="run")
    assert len(center) == 1
    assert center.items[0].count == 50


def test_different_sources_do_not_collapse(center):
    center.notify("Check failed", level=ERROR, source="mesh")
    center.notify("Check failed", level=ERROR, source="validation")
    assert len(center) == 2


def test_level_is_validated(center):
    with pytest.raises(ValueError):
        center.notify("bad", level="fatal")


def test_action_runs_and_is_reported(center):
    calls: list[int] = []
    note = center.notify(
        "Install failed", level=ERROR, action_label="Open the log",
        action=lambda: calls.append(1),
    )
    assert note.has_action
    assert note.trigger() is True
    assert calls == [1]


def test_notification_without_action_cannot_trigger(center):
    note = center.notify("Just info")
    assert not note.has_action
    assert note.trigger() is False


def test_subscribers_are_notified_and_can_unsubscribe(center):
    seen: list[str] = []
    unsubscribe = center.subscribe(lambda n: seen.append(n.title))
    center.notify("one")
    unsubscribe()
    center.notify("two")
    assert seen == ["one"]


def test_a_broken_subscriber_does_not_break_others(center):
    seen: list[str] = []

    def explode(_note):
        raise RuntimeError("listener bug")

    center.subscribe(explode)
    center.subscribe(lambda n: seen.append(n.title))
    center.notify("still delivered")
    assert seen == ["still delivered"]


def test_mark_all_read_and_unread_counts(center):
    center.notify("a", level=ERROR)
    center.notify("b", level=INFO)
    assert center.unread_by_level()[ERROR] == 1
    center.mark_all_read()
    assert center.unread_count() == 0


def test_history_survives_a_restart(tmp_path):
    path = tmp_path / "notes.json"
    first = NotificationCenter(path)
    first.notify("Solver finished", "2000 iterations", SUCCESS, source="run")
    first.notify("WSL2 blocked", "BIOS virtualization off", WARNING, source="wsl")

    second = NotificationCenter(path)
    second.load()
    assert [n.title for n in second.items] == ["WSL2 blocked", "Solver finished"]
    assert second.items[0].level == WARNING


def test_corrupt_history_is_ignored_not_fatal(tmp_path):
    path = tmp_path / "notes.json"
    path.write_text("{not json at all", encoding="utf-8")
    center = NotificationCenter(path)
    center.load()  # must not raise
    assert len(center) == 0


def test_stale_history_is_pruned(tmp_path):
    path = tmp_path / "notes.json"
    path.write_text(json.dumps({"version": 1, "items": [
        {"title": "ancient", "level": INFO, "created": 1},
        {"title": "recent", "level": INFO, "created": time.time()},
    ]}), encoding="utf-8")
    center = NotificationCenter(path)
    center.load()
    assert [n.title for n in center.items] == ["recent"]


def test_history_is_capped(tmp_path):
    from openfoam_gui.core.notifications import MAX_ITEMS

    center = NotificationCenter(tmp_path / "n.json")
    for i in range(MAX_ITEMS + 25):
        center.notify(f"event {i}", collapse=False)
    assert len(center) == MAX_ITEMS
    assert center.items[0].title == f"event {MAX_ITEMS + 24}"


def test_persistence_failure_never_raises():
    """A read-only config dir must not take the app down."""
    center = NotificationCenter(path=None, persist=True)
    center.notify("works without storage")
    center.save()  # no path: no-op
    assert len(center) == 1


def test_clear_empties_the_store(center):
    center.notify("a")
    center.clear()
    assert len(center) == 0


def test_dict_roundtrip_keeps_the_essentials():
    note = Notification("T", "B", WARNING, source="run", action_label="Go",
                        count=4, read=True)
    restored = Notification.from_dict(note.as_dict())
    assert (restored.title, restored.body, restored.level) == ("T", "B", WARNING)
    assert restored.count == 4 and restored.read is True
    assert restored.source == "run"
