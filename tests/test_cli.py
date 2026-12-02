from __future__ import annotations

import io
import json
import stat

from fixtures import (
    BASE,
    DAY,
    HOUR,
    FakeTelemost,
    group_chat,
    group_history,
    message,
    private_chat,
    seeded_store,
    thread_history,
)

from telemost_reader.cli import main
from telemost_reader.models import ThreadRef
from telemost_reader.store import Store
from telemost_reader.timeutil import now_mcs
from telemost_reader.views import thread_id_for


def _live() -> tuple[FakeTelemost, str]:
    group = group_chat()
    thread_id = thread_id_for(group.chat_id, BASE)
    history = group_history(thread_id=thread_id)
    fake = FakeTelemost(
        [group, private_chat()],
        {group.chat_id: history},
        {thread_id: (history[0], thread_history(thread_id))},
        active=[ThreadRef(thread_id, BASE + HOUR)],
    )
    return fake, thread_id


def test_chats_json_groups_only():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["chats", "--json"], stdout=out, client_factory=lambda: fake) == 0
    payload = json.loads(out.getvalue())
    assert len(payload) == 1
    assert payload[0]["name"] == "Релизы"

    out = io.StringIO()
    assert main(["chats", "--all", "--json"], stdout=out, client_factory=lambda: fake) == 0
    assert len(json.loads(out.getvalue())) == 2


def test_chats_query_and_limit():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["chats", "-q", "релиз", "-n", "1", "--json"], stdout=out, client_factory=lambda: fake) == 0
    assert len(json.loads(out.getvalue())) == 1


def test_whoami():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["whoami", "--json"], stdout=out, client_factory=lambda: fake) == 0
    assert json.loads(out.getvalue())["email"] == "me@example.com"


def test_read_includes_thread_replies():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["read", "Релизы", "--json"], stdout=out, client_factory=lambda: fake) == 0
    payload = json.loads(out.getvalue())
    assert len(payload) == 2
    assert payload[0]["replies"][0]["text"] == "Стенд принял релиз"


def test_read_human_output():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["read", "Релизы"], stdout=out, client_factory=lambda: fake) == 0
    text = out.getvalue()
    assert "Выкатили релиз на стенд" in text
    assert "Стенд принял релиз" in text
    assert "↳ тред" in text


def test_thread_command():
    fake, thread_id = _live()
    out = io.StringIO()
    assert main(["thread", thread_id, "--json"], stdout=out, client_factory=lambda: fake) == 0
    payload = json.loads(out.getvalue())
    assert payload["parent"]["text"] == "Выкатили релиз на стенд"
    assert payload["replies"][0]["text"] == "Стенд принял релиз"


def test_info_command():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["info", "Релизы", "--json"], stdout=out, client_factory=lambda: fake) == 0
    payload = json.loads(out.getvalue())
    assert payload["members"][0]["position"] == "Разработчик"


def test_sync_command_writes_archive(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    starter = message(now - DAY, "Старт", thread_id="pending", reply_count=1)
    thread_id = thread_id_for(group.chat_id, starter.ts_mcs)
    starter.thread_id = thread_id
    fake = FakeTelemost(
        [group],
        {group.chat_id: [starter, message(now - HOUR, "Финал")]},
        {thread_id: (starter, [message(now - HOUR // 2, "Ответ", chat_id=thread_id)])},
        active=[ThreadRef(thread_id, now - HOUR)],
    )
    db = tmp_path / "archive.db"
    out = io.StringIO()
    err = io.StringIO()
    assert (
        main(["sync", "--days", "7", "--db", str(db), "--json"], stdout=out, stderr=err, client_factory=lambda: fake)
        == 0
    )
    report = json.loads(out.getvalue())
    assert report["chats"] == 1
    assert report["threads"] == 1
    with Store(db) as store:
        assert len(store.messages(group.chat_id)) == 2


def test_remote_search():
    fake, _ = _live()
    out = io.StringIO()
    assert main(["search", "релиз", "--remote", "--json"], stdout=out, client_factory=lambda: fake) == 0
    assert len(json.loads(out.getvalue())) == 1


def test_archive_commands(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)

    out = io.StringIO()
    assert main(["stats", "--db", str(db), "--json"], stdout=out) == 0
    assert json.loads(out.getvalue())["messages"] == 5

    out = io.StringIO()
    assert main(["chats", "--archive", "--db", str(db), "--json"], stdout=out) == 0
    assert [chat["name"] for chat in json.loads(out.getvalue())] == ["Релизы"]

    out = io.StringIO()
    assert main(["search", "релиз", "--db", str(db), "--json"], stdout=out) == 0
    assert len(json.loads(out.getvalue())) == 3

    out = io.StringIO()
    assert main(["search", "релиз", "--chat", "Релизы", "--db", str(db), "--json"], stdout=out) == 0
    assert len(json.loads(out.getvalue())) == 3


def test_read_archive(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--db", str(db), "--json"], stdout=out) == 0
    payload = json.loads(out.getvalue())
    assert len(payload) == 2
    assert payload[0]["replies"][0]["text"] == "Стенд принял релизы"


def test_export_to_file(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    target = tmp_path / "export.md"
    err = io.StringIO()
    assert main(["export", "--db", str(db), "--format", "md", "-o", str(target)], stderr=err) == 0
    assert target.exists()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert "Релизы" in target.read_text(encoding="utf-8")
    assert "Записано 4 сообщений" in err.getvalue()


def test_export_to_stdout(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["export", "--db", str(db), "--format", "jsonl"], stdout=out) == 0
    assert len(out.getvalue().strip().splitlines()) == 4


def test_prune_dry_run(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["prune", "--db", str(db), "--days", "0", "--dry-run", "--json"], stdout=out) == 0
    result = json.loads(out.getvalue())
    assert result["messages"] == 5
    assert result["deleted"] == 0
    with Store(db) as store:
        assert store.stats()["messages"] == 5


def test_watch_once_json(tmp_path):
    now = now_mcs()
    group = group_chat(last_ts=now)
    fake = FakeTelemost([group], {group.chat_id: [message(now - HOUR, "Свежее сообщение")]})
    db = tmp_path / "archive.db"
    groups = tmp_path / "empty-watch.txt"
    groups.write_text("# all groups\n", encoding="utf-8")
    out = io.StringIO()
    assert (
        main(
            ["watch", "--once", "--json", "--groups-file", str(groups), "--db", str(db)],
            stdout=out,
            client_factory=lambda: fake,
        )
        == 0
    )
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines[0]["text"] == "Свежее сообщение"
    with Store(db) as store:
        assert len(store.messages(group.chat_id)) == 1


def test_missing_cookie_is_a_clean_error(tmp_path):
    err = io.StringIO()
    code = main(["--env", str(tmp_path / "missing.env"), "whoami"], stderr=err)
    assert code == 1
    assert "не найден" in err.getvalue().lower()


def test_flags_after_command(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["stats", "--db", str(db), "--json"], stdout=out) == 0
    assert json.loads(out.getvalue())["messages"] == 5


def test_archive_tree_loads_parent_outside_page(tmp_path):
    from telemost_reader.models import ReplyRef

    db = tmp_path / "archive.db"
    with Store(db) as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages(
            [
                message(BASE, "Исходная заявка"),
                message(
                    BASE + 100,
                    "Ответ на заявку",
                    reply_to=ReplyRef(BASE, author="Иван Петров", text="Исходная заявка"),
                ),
            ]
        )
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--limit", "1", "--db", str(db)], stdout=out) == 0
    text = out.getvalue()
    assert "Исходная заявка" in text
    assert "Ответ на заявку" in text
    assert "    ↳ [" in text


def _watch_fake() -> FakeTelemost:
    now = now_mcs()
    first = group_chat("3/0/1", "Релизы", last_ts=now)
    second = group_chat("3/0/2", "Проект X", last_ts=now)
    return FakeTelemost(
        [first, second],
        {
            first.chat_id: [message(now - HOUR, "Новое в Релизах")],
            second.chat_id: [message(now - HOUR, "Новое в Проекте X")],
        },
    )


def test_watch_groups_file_filters_chats(tmp_path):
    groups = tmp_path / "watch.txt"
    groups.write_text("# monitoring\nРелизы\n", encoding="utf-8")
    out = io.StringIO()
    err = io.StringIO()
    assert (
        main(
            ["watch", "--once", "--json", "--groups-file", str(groups), "--db", str(tmp_path / "a.db")],
            stdout=out,
            stderr=err,
            client_factory=_watch_fake,
        )
        == 0
    )
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines and all(line["chat"] == "Релизы" for line in lines)
    assert "Мониторинг 1" in err.getvalue()


def test_watch_human_output_has_group_header(tmp_path):
    groups = tmp_path / "watch.txt"
    groups.write_text("Релизы\n", encoding="utf-8")
    out = io.StringIO()
    assert (
        main(
            ["watch", "--once", "--groups-file", str(groups), "--db", str(tmp_path / "a.db")],
            stdout=out,
            stderr=io.StringIO(),
            client_factory=_watch_fake,
        )
        == 0
    )
    assert "=== Релизы ===" in out.getvalue()
    assert "Новое в Релизах" in out.getvalue()


def test_watch_empty_groups_file_monitors_all(tmp_path):
    groups = tmp_path / "watch.txt"
    groups.write_text("# nothing selected\n", encoding="utf-8")
    out = io.StringIO()
    assert (
        main(
            ["watch", "--once", "--json", "--groups-file", str(groups), "--db", str(tmp_path / "a.db")],
            stdout=out,
            stderr=io.StringIO(),
            client_factory=_watch_fake,
        )
        == 0
    )
    names = {json.loads(line)["chat"] for line in out.getvalue().splitlines()}
    assert names == {"Релизы", "Проект X"}


def test_watch_groups_file_unknown_chat(tmp_path):
    groups = tmp_path / "watch.txt"
    groups.write_text("Нет такой группы\n", encoding="utf-8")
    err = io.StringIO()
    code = main(
        ["watch", "--once", "--groups-file", str(groups), "--db", str(tmp_path / "a.db")],
        stderr=err,
        client_factory=_watch_fake,
    )
    assert code == 1
    assert "Строка 1" in err.getvalue()


def test_watch_chat_overrides_groups_file(tmp_path):
    groups = tmp_path / "watch.txt"
    groups.write_text("Релизы\n", encoding="utf-8")
    out = io.StringIO()
    err = io.StringIO()
    assert (
        main(
            [
                "watch",
                "--once",
                "--json",
                "--chat",
                "Проект X",
                "--groups-file",
                str(groups),
                "--db",
                str(tmp_path / "a.db"),
            ],
            stdout=out,
            stderr=err,
            client_factory=_watch_fake,
        )
        == 0
    )
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert lines[0]["chat"] == "Проект X"
    assert "игнорируется" in err.getvalue()


def test_color_always_adds_ansi_to_read(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--color", "always", "--db", str(db)], stdout=out) == 0
    assert "\x1b[44m" in out.getvalue()  # group background
    assert "\x1b[36m" in out.getvalue()  # date
    assert "\x1b[33m" in out.getvalue()  # author


def test_color_never_has_no_ansi(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--color", "never", "--db", str(db)], stdout=out) == 0
    assert "\x1b[" not in out.getvalue()


def test_json_ignores_color_flag(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        seeded_store(store)
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--json", "--color", "always", "--db", str(db)], stdout=out) == 0
    assert "\x1b[" not in out.getvalue()


def test_important_message_is_highlighted_in_cli(tmp_path):
    db = tmp_path / "archive.db"
    with Store(db) as store:
        store.upsert_conversation(group_chat())
        store.upsert_messages([message(BASE, "Срочно", is_important=True)])
    out = io.StringIO()
    assert main(["read", "Релизы", "--archive", "--color", "always", "--db", str(db)], stdout=out) == 0
    text = out.getvalue()
    assert "[!!! ВАЖНОЕ !!!]" in text
    assert "\x1b[41m" in text


def test_send_command_writes_archive(tmp_path):
    fake, _ = _live()
    db = tmp_path / "archive.db"
    out, err = io.StringIO(), io.StringIO()
    code = main(
        ["send", "Релизы", "Привет", "склад", "--yes", "--json", "--db", str(db)],
        stdout=out,
        stderr=err,
        stdin=io.StringIO(""),
        client_factory=lambda: fake,
    )
    assert code == 0
    payload = json.loads(out.getvalue())
    assert payload["name"] == "Релизы"
    assert payload["archived"] is True
    assert fake.sent[0]["text"] == "Привет склад"
    with Store(db) as store:
        stored = store.messages("3/0/100")[-1]
    assert stored.text == "Привет склад"
    assert payload["ts_mcs"] == stored.ts_mcs


def test_send_prompts_and_cancels():
    fake, _ = _live()
    err = io.StringIO()
    code = main(
        ["send", "Релизы", "Привет", "--no-archive"],
        stdout=io.StringIO(),
        stderr=err,
        stdin=io.StringIO("n\n"),
        client_factory=lambda: fake,
    )
    assert code == 0
    assert fake.sent == []
    assert "Отменено" in err.getvalue()
    assert "Подтвердить" in err.getvalue()


def test_send_prompt_accepts_yes():
    fake, _ = _live()
    code = main(
        ["send", "Релизы", "Привет", "--no-archive"],
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        stdin=io.StringIO("да\n"),
        client_factory=lambda: fake,
    )
    assert code == 0
    assert fake.sent[0]["text"] == "Привет"


def test_send_dry_run_sends_nothing(tmp_path):
    fake, _ = _live()
    db = tmp_path / "archive.db"
    out = io.StringIO()
    code = main(
        ["send", "Релизы", "Привет", "--dry-run", "--db", str(db)],
        stdout=out,
        stderr=io.StringIO(),
        stdin=io.StringIO(""),
        client_factory=lambda: fake,
    )
    assert code == 0
    assert fake.sent == []
    assert "Будет отправлено" in out.getvalue()
    assert not db.exists()


def test_send_important_and_no_archive(tmp_path):
    fake, _ = _live()
    db = tmp_path / "archive.db"
    out = io.StringIO()
    code = main(
        ["send", "Релизы", "Срочно", "--important", "--yes", "--no-archive", "--json", "--db", str(db)],
        stdout=out,
        stderr=io.StringIO(),
        stdin=io.StringIO(""),
        client_factory=lambda: fake,
    )
    assert code == 0
    payload = json.loads(out.getvalue())
    assert payload["important"] is True
    assert payload["archived"] is False
    assert fake.sent[0]["important"] is True
    assert not db.exists()
