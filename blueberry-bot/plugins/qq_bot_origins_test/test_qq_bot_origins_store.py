import gzip
import json
from pathlib import Path

from _qq_bot_origins_for_test.config import Config
from _qq_bot_origins_for_test.store import QQBotOriginStore

JOINED = "2026-01-01T00:00:00+08:00"


def _base_path(tmp_path) -> Path:
    return tmp_path / "config" / "qq_bot_origins.json"


def _active_path(tmp_path, compress: bool = False) -> Path:
    base = str(_base_path(tmp_path))
    return Path(base + ".gz") if compress else Path(base)


def _make_store(tmp_path, compress: bool = False) -> QQBotOriginStore:
    return QQBotOriginStore(str(_base_path(tmp_path)), compress=compress)


def _read_gzip_json(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def test_config_defaults_to_uncompressed():
    assert Config().qq_origin_gzip is False


def test_plain_store_roundtrip_by_default(tmp_path):
    store = _make_store(tmp_path)
    path = _active_path(tmp_path)

    assert store.compress is False
    assert store.config_path == str(path)

    assert store.record_user("qquser_AAA", "bot1") is True
    assert store.record_user("qquser_AAA", "bot1") is False
    assert store.record_nickname("qquser_AAA", "bot1", "小明") is True
    assert store.record_nickname("qquser_AAA", "bot1", "小明") is False

    assert store.record_group("qqgroup_BBB", "bot1") is True
    assert store.needs_group_info("qqgroup_BBB", "bot1") is True
    assert (
        store.record_group_info(
            "qqgroup_BBB",
            "bot1",
            name="测试群",
            description="群简介",
            member_count=42,
            joined_at=JOINED,
        )
        is True
    )
    assert store.needs_group_info("qqgroup_BBB", "bot1") is False
    assert store.is_dirty is True
    assert not path.exists()  # 记录只标记 dirty，不立即落盘

    store.save()
    assert store.is_dirty is False
    assert path.exists()
    assert not _active_path(tmp_path, True).exists()

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {
        "_version": 4,
        "bot1": {
            "users": {"qquser_AAA": {"nickname": "小明"}},
            "groups": {
                "qqgroup_BBB": {
                    "name": "测试群",
                    "description": "群简介",
                    "member_count": 42,
                    "joined_at": JOINED,
                }
            },
        },
    }

    reloaded = QQBotOriginStore(str(_base_path(tmp_path)))
    reloaded.load()
    assert reloaded.is_dirty is False
    assert reloaded.get_bot_ids("qquser_AAA") == ["bot1"]
    assert reloaded.get_nickname("qquser_AAA") == "小明"
    assert reloaded.get_group_entry("qqgroup_BBB") == {
        "name": "测试群",
        "description": "群简介",
        "member_count": 42,
        "joined_at": JOINED,
    }
    assert reloaded.nickname_count == 1
    assert reloaded.group_info_count == 1


def test_gzip_store_roundtrip(tmp_path):
    store = _make_store(tmp_path, compress=True)
    path = _active_path(tmp_path, True)

    assert store.compress is True
    assert store.config_path == str(path)

    assert store.record_user("qquser_AAA", "bot1") is True
    assert store.record_nickname("qquser_AAA", "bot1", "小明") is True
    assert store.record_group("qqgroup_BBB", "bot1") is True
    assert (
        store.record_group_info(
            "qqgroup_BBB", "bot1", name="测试群", member_count=3
        )
        is True
    )
    store.save()

    assert path.exists()
    assert not _active_path(tmp_path).exists()

    data = _read_gzip_json(path)
    assert data["_version"] == 4
    assert data["bot1"]["users"] == {"qquser_AAA": {"nickname": "小明"}}
    assert data["bot1"]["groups"]["qqgroup_BBB"]["name"] == "测试群"

    reloaded = QQBotOriginStore(str(_base_path(tmp_path)), compress=True)
    reloaded.load()
    assert reloaded.get_nickname("qquser_AAA") == "小明"
    assert reloaded.get_group_entry("qqgroup_BBB")["name"] == "测试群"


def test_gz_suffix_infers_compress(tmp_path):
    store = QQBotOriginStore(str(_base_path(tmp_path)) + ".gz")

    assert store.compress is True
    assert store.config_path.endswith(".gz")
    assert store.other_path == str(_base_path(tmp_path))


def test_save_if_dirty_only_writes_when_dirty(tmp_path):
    store = _make_store(tmp_path)
    path = _active_path(tmp_path)

    assert store.save_if_dirty() is False
    assert not path.exists()

    store.record_user("qquser_AAA", "bot1")
    assert store.is_dirty is True

    assert store.save_if_dirty() is True
    assert store.is_dirty is False
    assert path.exists()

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


def test_record_nickname_requires_existing_user(tmp_path):
    store = _make_store(tmp_path)

    assert store.record_nickname("qquser_AAA", "bot1", "小明") is False
    assert store.get_bot_ids("qquser_AAA") == []


def test_nickname_updates_and_ignores_empty(tmp_path):
    store = _make_store(tmp_path)
    store.record_user("qquser_AAA", "bot1")

    assert store.record_nickname("qquser_AAA", "bot1", "   ") is False
    assert store.record_nickname("qquser_AAA", "bot1", "小明") is True
    assert store.get_nickname("qquser_AAA") == "小明"

    assert store.record_nickname("qquser_AAA", "bot1", "小明") is False
    assert store.record_nickname("qquser_AAA", "bot1", "小红") is True
    assert store.get_nickname("qquser_AAA") == "小红"
    assert store.nickname_count == 1


def test_group_info_updates_and_keeps_fields(tmp_path):
    store = _make_store(tmp_path)
    store.record_group("qqgroup_BBB", "bot1")

    assert store.needs_group_info("qqgroup_BBB", "bot1") is True
    assert store.record_group_info("qqgroup_BBB", "bot1", name="群名") is True
    assert store.needs_group_info("qqgroup_BBB", "bot1") is False
    assert store.record_group_info("qqgroup_BBB", "bot1", name="群名") is False

    assert (
        store.record_group_info(
            "qqgroup_BBB", "bot1", member_count=10, joined_at=JOINED
        )
        is True
    )
    assert store.get_group_entry("qqgroup_BBB") == {
        "name": "群名",
        "member_count": 10,
        "joined_at": JOINED,
    }


def test_missing_file_starts_empty(tmp_path):
    store = _make_store(tmp_path)
    store.load()

    assert store.is_dirty is False
    assert store.stats() == {}
    assert store.get_bot_ids("qquser_AAA") == []


def test_corrupt_file_starts_empty(tmp_path):
    path = _active_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    store = QQBotOriginStore(str(_base_path(tmp_path)))
    store.load()

    assert store.is_dirty is False
    assert store.stats() == {}


def test_unknown_version_is_tolerated(tmp_path):
    path = _active_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "_version": 99,
                "bot1": {
                    "users": {"qquser_AAA": {"nickname": "小明"}},
                    "groups": {},
                },
            }
        ),
        encoding="utf-8",
    )

    store = QQBotOriginStore(str(_base_path(tmp_path)))
    store.load()

    assert store.is_dirty is False
    assert store.get_nickname("qquser_AAA") == "小明"


def test_migrates_v2_lists_and_nicknames_to_v4(tmp_path):
    path = _active_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "_version": 2,
                "bot1": {
                    "users": ["qquser_AAA"],
                    "groups": ["qqgroup_BBB"],
                },
                "nicknames": {"qquser_AAA": "小明"},
            }
        ),
        encoding="utf-8",
    )

    store = QQBotOriginStore(str(_base_path(tmp_path)))
    store.load()

    assert store.get_nickname("qquser_AAA") == "小明"
    assert store.get_group_entry("qqgroup_BBB") == {}
    assert store.needs_group_info("qqgroup_BBB", "bot1") is True

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["_version"] == 4
    assert data["bot1"]["users"] == {"qquser_AAA": {"nickname": "小明"}}
    assert data["bot1"]["groups"] == {"qqgroup_BBB": {}}


def test_migrates_v3_group_info_to_v4(tmp_path):
    path = _active_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "_version": 3,
                "bot1": {
                    "users": ["qquser_AAA"],
                    "groups": ["qqgroup_BBB"],
                },
                "nicknames": {"qquser_AAA": "小明"},
                "group_info": {
                    "qqgroup_BBB": {
                        "name": "群名",
                        "description": "简介",
                        "member_count": 7,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    store = QQBotOriginStore(str(_base_path(tmp_path)))
    store.load()

    assert store.get_nickname("qquser_AAA") == "小明"
    assert store.get_group_entry("qqgroup_BBB") == {
        "name": "群名",
        "description": "简介",
        "member_count": 7,
    }

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["_version"] == 4
    assert "group_info" not in data
    assert "nicknames" not in data
    assert data["bot1"]["groups"]["qqgroup_BBB"]["name"] == "群名"


def test_convert_plain_to_gzip(tmp_path):
    base = _active_path(tmp_path)
    base.parent.mkdir(parents=True)
    base.write_text(
        json.dumps(
            {
                "_version": 2,
                "bot1": {"users": ["qquser_AAA"], "groups": ["qqgroup_BBB"]},
                "nicknames": {"qquser_AAA": "小明"},
            }
        ),
        encoding="utf-8",
    )

    store = QQBotOriginStore(str(_base_path(tmp_path)), compress=True)
    store.load()

    assert store.get_nickname("qquser_AAA") == "小明"
    assert store.is_dirty is False
    assert _active_path(tmp_path, True).exists()
    assert not base.exists()

    data = _read_gzip_json(_active_path(tmp_path, True))
    assert data["_version"] == 4
    assert data["bot1"]["users"] == {"qquser_AAA": {"nickname": "小明"}}


def test_convert_gzip_to_plain(tmp_path):
    gz = _active_path(tmp_path, True)
    gz.parent.mkdir(parents=True)
    with gzip.open(gz, "wt", encoding="utf-8") as f:
        json.dump(
            {
                "_version": 2,
                "bot1": {"users": ["qquser_AAA"], "groups": ["qqgroup_BBB"]},
                "nicknames": {"qquser_AAA": "小明"},
            },
            f,
        )

    store = QQBotOriginStore(str(_base_path(tmp_path)), compress=False)
    store.load()

    assert store.get_nickname("qquser_AAA") == "小明"
    assert store.is_dirty is False
    assert _active_path(tmp_path).exists()
    assert not gz.exists()

    data = json.loads(_active_path(tmp_path).read_text(encoding="utf-8"))
    assert data["_version"] == 4


def test_removes_other_format_when_both_exist(tmp_path):
    base = _active_path(tmp_path, False)
    gz = _active_path(tmp_path, True)
    base.parent.mkdir(parents=True)
    base.write_text(
        json.dumps(
            {
                "_version": 2,
                "bot1": {"users": ["qquser_AAA"], "groups": []},
                "nicknames": {},
            }
        ),
        encoding="utf-8",
    )
    with gzip.open(gz, "wt", encoding="utf-8") as f:
        json.dump(
            {
                "_version": 2,
                "bot2": {"users": ["qquser_BBB"], "groups": []},
                "nicknames": {},
            },
            f,
        )

    store = QQBotOriginStore(str(_base_path(tmp_path)), compress=False)
    store.load()

    # 以当前配置的普通 JSON 为准
    assert store.get_bot_ids("qquser_AAA") == ["bot1"]
    assert store.get_bot_ids("qquser_BBB") == []
    assert base.exists()
    assert not gz.exists()


def test_falls_back_to_other_format_when_configured_is_corrupt(tmp_path):
    base = _active_path(tmp_path)
    gz = _active_path(tmp_path, True)
    base.parent.mkdir(parents=True)
    base.write_text("{not json", encoding="utf-8")
    with gzip.open(gz, "wt", encoding="utf-8") as f:
        json.dump(
            {
                "_version": 2,
                "bot1": {"users": ["qquser_AAA"], "groups": []},
                "nicknames": {"qquser_AAA": "小明"},
            },
            f,
        )

    store = QQBotOriginStore(str(_base_path(tmp_path)), compress=False)
    store.load()

    assert store.get_bot_ids("qquser_AAA") == ["bot1"]
    assert store.get_nickname("qquser_AAA") == "小明"
    # 用另一格式的有效数据修复当前格式，并删除另一格式
    assert base.exists()
    assert not gz.exists()
    data = json.loads(base.read_text(encoding="utf-8"))
    assert data["_version"] == 4
    assert data["bot1"]["users"] == {"qquser_AAA": {"nickname": "小明"}}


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
    assert _active_path(tmp_path).exists()
