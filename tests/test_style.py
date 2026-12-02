from __future__ import annotations

import io

from telemost_reader import style


def test_color_modes():
    stream = io.StringIO()
    assert style.enabled(stream, "never") is False
    assert style.enabled(stream, "always") is True
    assert style.enabled(stream, "auto") is False


def test_no_color_disables_auto_but_not_always(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setenv("NO_COLOR", "1")
    assert style.enabled(stream, "auto") is False
    assert style.enabled(stream, "always") is True


def test_group_and_message_headers():
    assert style.group("Группа", False) == "Группа"
    assert "\x1b[44m" in style.group("Группа", True)
    assert "[!!! ВАЖНОЕ !!!]" in style.message_header("10:00", "Иван", True, False)
    assert "\x1b[41m" in style.message_header("10:00", "Иван", True, True)
