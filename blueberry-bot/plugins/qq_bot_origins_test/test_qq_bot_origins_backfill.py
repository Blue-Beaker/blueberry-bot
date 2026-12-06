import json

from _qq_bot_origins_for_test import backfill as backfill_module
from _qq_bot_origins_for_test.store import QQBotOriginStore

USER_A = "qquser_" + "A" * 32
USER_D = "qquser_" + "D" * 32
GROUP_B = "qqgroup_" + "B" * 32


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _store(tmp_path) -> QQBotOriginStore:
    return QQBotOriginStore(str(tmp_path / "origins.json"))


def test_collect_qq_ids_finds_users_and_groups(tmp_path):
    root = tmp_path / "data"
    _write(root / "a.json", {"x": [USER_A, GROUP_B]})

    users, groups = backfill_module.collect_qq_ids([root])

    assert users == {USER_A}
    assert groups == {GROUP_B}


def test_collect_qq_ids_only_reads_json_and_dedupes(tmp_path):
    root = tmp_path / "data"
    file = root / "a.json"
    _write(file, {"x": [USER_A]})
    _write(root / "ignored.txt", {"x": ["qquser_" + "C" * 32]})

    users, _ = backfill_module.collect_qq_ids([root, file])

    assert users == {USER_A}


def test_backfill_adds_missing_ids(tmp_path):
    root = tmp_path / "data"
    _write(root / "profile_links.json", {"linked_ids": [USER_A]})
    _write(root / "say.json", {"group_overrides": {GROUP_B: {}}})

    store = _store(tmp_path)
    result = backfill_module.backfill(store, "bot1", [root])

    assert result.added_users == [USER_A]
    assert result.added_groups == [GROUP_B]
    assert result.skipped == 0
    assert result.conflicts == []

    reloaded = _store(tmp_path)
    reloaded.load()
    assert reloaded.get_bot_ids(USER_A) == ["bot1"]
    assert reloaded.get_bot_ids(GROUP_B) == ["bot1"]


def test_backfill_skips_existing_and_does_not_overwrite_conflicts(tmp_path):
    root = tmp_path / "data"
    _write(root / "data.json", {"ids": [USER_A, USER_D]})

    store = _store(tmp_path)
    store.record_user(USER_A, "bot1")

    result = backfill_module.backfill(store, "bot1", [root])
    assert result.added_users == [USER_D]
    assert result.skipped == 1
    assert result.conflicts == []

    # 再回填到另一个 bot：已属于 bot1 的 ID 应记为冲突，而不是被覆盖
    result2 = backfill_module.backfill(store, "bot2", [root])
    assert result2.added_users == []
    assert result2.conflicts == [(USER_A, ["bot1"]), (USER_D, ["bot1"])]
    assert store.get_bot_ids(USER_A) == ["bot1"]
