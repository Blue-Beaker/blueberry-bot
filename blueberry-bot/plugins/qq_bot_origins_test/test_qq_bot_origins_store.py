import json

from _qq_bot_origins_for_test.store import QQBotOriginStore


def _make_store(tmp_path) -> QQBotOriginStore:
    return QQBotOriginStore(str(tmp_path / "config" / "qq_bot_origins.json"))


def _origin_path(tmp_path):
    return tmp_path / "config" / "qq_bot_origins.json"


def test_record_and_reload(tmp_path):
    store = _make_store(tmp_path)
    path = _origin_path(tmp_path)

    assert store.record_user("qquser_AAA", "bot1") is True
    assert store.record_user("qquser_AAA", "bot1") is False
    assert store.record_group("qqgroup_BBB", "bot1") is True
    assert store.is_dirty is True
    assert not path.exists()  # 记录只标记 dirty，不立即落盘

    store.save()
    assert store.is_dirty is False

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {
        "_version": 1,
        "bot1": {"users": ["qquser_AAA"], "groups": ["qqgroup_BBB"]},
    }

    reloaded = QQBotOriginStore(str(path))
    reloaded.load()
    assert reloaded.is_dirty is False
    assert reloaded.get_bot_ids("qquser_AAA") == ["bot1"]
    assert reloaded.get_bot_id("qqgroup_BBB") == "bot1"
    assert reloaded.get_bot_ids("qquser_missing") == []


def test_save_if_dirty_only_writes_when_dirty(tmp_path):
    store = _make_store(tmp_path)
    path = _origin_path(tmp_path)

    assert store.save_if_dirty() is False
    assert not path.exists()

    store.record_user("qquser_AAA", "bot1")
    assert store.is_dirty is True

    assert store.save_if_dirty() is True
    assert store.is_dirty is False
    assert path.exists()

    # 已无修改时不应重复写盘
    mtime = path.stat().st_mtime_ns
    assert store.save_if_dirty() is False
    assert path.stat().st_mtime_ns == mtime


def test_conflict_records_both_bots(tmp_path):
    store = _make_store(tmp_path)
    store.record_user("qquser_AAA", "bot2")
    store.record_user("qquser_AAA", "bot1")

    assert store.is_dirty is True
    assert store.get_bot_ids("qquser_AAA") == ["bot1", "bot2"]
    assert store.stats() == {
        "bot1": {"users": 1, "groups": 0},
        "bot2": {"users": 1, "groups": 0},
    }


def test_missing_file_starts_empty(tmp_path):
    store = _make_store(tmp_path)
    store.load()

    assert store.is_dirty is False
    assert store.stats() == {}
    assert store.get_bot_ids("qquser_AAA") == []


def test_corrupt_file_starts_empty(tmp_path):
    path = _origin_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    store = QQBotOriginStore(str(path))
    store.load()

    assert store.is_dirty is False
    assert store.stats() == {}


def test_unknown_version_is_tolerated(tmp_path):
    path = _origin_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "_version": 99,
                "bot1": {"users": ["qquser_AAA"], "groups": []},
            }
        ),
        encoding="utf-8",
    )

    store = QQBotOriginStore(str(path))
    store.load()

    assert store.is_dirty is False
    assert store.get_bot_ids("qquser_AAA") == ["bot1"]


def test_bulk_record_dedupes_sorts_and_saves(tmp_path):
    store = _make_store(tmp_path)

    added_users, added_groups = store.bulk_record(
        "bot1",
        ["qquser_B", "qquser_A", "qquser_A"],
        ["qqgroup_C"],
    )

    assert added_users == ["qquser_A", "qquser_B"]
    assert added_groups == ["qqgroup_C"]
    assert store.get_bot_ids("qquser_A") == ["bot1"]
    # 回填是一次显式批量操作，结束后应立即落盘
    assert store.is_dirty is False
    assert _origin_path(tmp_path).exists()
