import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from _qq_bot_origins_for_test.group_info import fetch_and_record_group_info
from _qq_bot_origins_for_test.store import QQBotOriginStore

RAW_GROUP = "qqgroup_" + "B" * 32
GROUP_OPENID = "B" * 32


class FakeBot:
    self_id = "bot1"

    def __init__(self, info=None, state=None, fail_info=False, fail_state=False):
        self.info = info
        self.state = state
        self.fail_info = fail_info
        self.fail_state = fail_state

    async def get_group_info(self, *, group_id):
        assert group_id == GROUP_OPENID
        if self.fail_info:
            raise RuntimeError("info failed")
        return self.info

    async def get_group_bot_state(self, *, group_id):
        assert group_id == GROUP_OPENID
        if self.fail_state:
            raise RuntimeError("state failed")
        return self.state


def _store(tmp_path) -> QQBotOriginStore:
    return QQBotOriginStore(str(tmp_path / "origins.json"))


def test_fetch_records_group_info(tmp_path):
    store = _store(tmp_path)
    store.record_group(RAW_GROUP, "bot1")
    bot = FakeBot(
        info=SimpleNamespace(
            group_name="测试群",
            group_finger_memo="群简介",
            group_member_num=42,
        ),
        state=SimpleNamespace(
            joined_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        ),
    )

    ok = asyncio.run(
        fetch_and_record_group_info(bot, store, RAW_GROUP, GROUP_OPENID)
    )

    assert ok is True
    assert store.needs_group_info(RAW_GROUP, "bot1") is False
    assert store.get_group_entry(RAW_GROUP) == {
        "name": "测试群",
        "description": "群简介",
        "member_count": 42,
        "joined_at": "2026-01-02T03:04:05+00:00",
    }


def test_fetch_uses_joined_at_hint_when_state_fails(tmp_path):
    store = _store(tmp_path)
    store.record_group(RAW_GROUP, "bot1")
    bot = FakeBot(
        info=SimpleNamespace(
            group_name="测试群",
            group_finger_memo="",
            group_member_num=1,
        ),
        fail_state=True,
    )
    hint = "2026-05-05T00:00:00+08:00"

    ok = asyncio.run(
        fetch_and_record_group_info(
            bot, store, RAW_GROUP, GROUP_OPENID, joined_at_hint=hint
        )
    )

    assert ok is True
    entry = store.get_group_entry(RAW_GROUP)
    assert entry["name"] == "测试群"
    assert entry["joined_at"] == hint
    assert "description" not in entry


def test_fetch_returns_false_when_info_fails(tmp_path):
    store = _store(tmp_path)
    store.record_group(RAW_GROUP, "bot1")
    bot = FakeBot(fail_info=True, state=None)

    ok = asyncio.run(
        fetch_and_record_group_info(bot, store, RAW_GROUP, GROUP_OPENID)
    )

    assert ok is False
    assert store.get_group_entry(RAW_GROUP) == {}
    assert store.needs_group_info(RAW_GROUP, "bot1") is True
