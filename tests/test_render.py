from __future__ import annotations

from fixtures import BASE, group_chat, message

from telemost_reader.models import ReplyRef
from telemost_reader.render import render_chats, render_tree


def test_render_tree_nests_reply_chain():
    root = message(BASE, "Заявка на КСО", author="Анна Смирнова")
    child = message(
        BASE + 10,
        "Перестановка ПО",
        author="Иван Петров",
        reply_to=ReplyRef(BASE, author="Анна Смирнова", text="Заявка на КСО"),
    )
    grandchild = message(
        BASE + 20,
        "+",
        author="Пётр Смирнов",
        reply_to=ReplyRef(BASE + 10, author="Иван Петров", text="Перестановка ПО"),
    )
    unrelated = message(BASE + 5, "Сообщение вне ветки")

    rendered = render_tree([root, child, grandchild, unrelated])
    assert rendered.index("Заявка на КСО") < rendered.index("Перестановка ПО") < rendered.index("+")
    assert "    ↳ [2026-09-23 14:05] Иван Петров" in rendered
    assert "        ↳ [2026-09-23 14:05] Пётр Смирнов" in rendered
    assert "Сообщение вне ветки" in rendered


def test_render_tree_keeps_orphan_reply_with_reference():
    orphan = message(
        BASE + 10,
        "Ответ без родителя на странице",
        reply_to=ReplyRef(BASE - 1000, author="Анна Смирнова", text="Старая заявка"),
    )
    rendered = render_tree([orphan])
    assert "↳ ответ на [2026-09-23 14:04] Анна Смирнова: Старая заявка" in rendered


def test_important_marker_is_visible_without_color():
    rendered = render_tree([message(BASE, "Срочно", is_important=True)])
    assert "[!!! ВАЖНОЕ !!!]" in rendered


def test_color_highlights_date_author_and_important():
    ordinary = render_tree([message(BASE, "Обычное")], color=True)
    assert "\x1b[36m" in ordinary  # cyan date
    assert "\x1b[33m" in ordinary  # yellow author

    important = render_tree([message(BASE, "Срочно", is_important=True)], color=True)
    assert "[!!! ВАЖНОЕ !!!]" in important
    assert "\x1b[41m" in important  # red background


def test_group_header_has_background():
    out = render_chats([group_chat()], color=True)
    assert "\x1b[44m" in out
