"""QQ bot ID 来源存储。

记录每个 QQ 原始 ID（``qquser_*`` / ``qqgroup_*``）来自哪个 QQ bot 账号
（``bot.self_id``，即 ``QQ_BOTS`` 配置中的 AppID）。

文件 ``config/qq_bot_origins.json`` 结构::

    {
      "_version": 1,
      "1904627040": {
        "users": ["qquser_..."],
        "groups": ["qqgroup_..."]
      }
    }

内存中除了按 bot 分组的数据外，还维护 ``raw_id -> [bot_id]`` 的反向索引，
供查询使用。正常情况下一个 raw_id 只对应一个 bot；若出现多个会记录 warning。

修改只标记 ``is_dirty``，由调用方通过 ``save_if_dirty()``（定时自动保存）或
``save()`` 落盘；``load()`` / ``save()`` 之后 ``is_dirty`` 为 False。
"""

from __future__ import annotations

import json
import os
from typing import Any

from nonebot import logger

ORIGIN_FILE_VERSION = 1
USERS_KEY = "users"
GROUPS_KEY = "groups"
_DEFAULT_PATH = "config/qq_bot_origins.json"


class QQBotOriginStore:
    """QQ ID 来源存储，数据按 bot 账号分组。"""

    def __init__(self, config_path: str = _DEFAULT_PATH) -> None:
        self.config_path = config_path
        # bot_id -> {"users": set[str], "groups": set[str]}
        self.bots: dict[str, dict[str, set[str]]] = {}
        # raw_id -> [bot_id]（已排序）
        self._index: dict[str, list[str]] = {}
        self._loaded = False
        # 是否存在尚未落盘的修改
        self._dirty = False

    # ═══════════════════════════════════════════════════
    #  加载 / 保存
    # ═══════════════════════════════════════════════════

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()

    def load(self) -> None:
        """从磁盘加载；文件缺失或损坏时按空库处理，不阻塞启动。"""
        self._loaded = True
        self.bots = {}
        self._index = {}
        self._dirty = False
        if not os.path.exists(self.config_path):
            return
        try:
            with open(self.config_path, encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning(f"读取 QQ ID 来源文件失败，按空库启动: {e}")
            return
        if not isinstance(data, dict):
            logger.warning("QQ ID 来源文件格式不正确，按空库启动")
            return

        version = data.get("_version", 1)
        if not isinstance(version, int) or version > ORIGIN_FILE_VERSION:
            logger.warning(
                f"QQ ID 来源文件版本 {version!r} 高于当前支持的版本 "
                f"{ORIGIN_FILE_VERSION}，将按当前格式尝试读取"
            )

        for bot_id, entry in data.items():
            if bot_id.startswith("_") or not isinstance(entry, dict):
                continue
            for kind in (USERS_KEY, GROUPS_KEY):
                values = entry.get(kind, [])
                if not isinstance(values, list):
                    continue
                for raw_id in values:
                    if isinstance(raw_id, str) and raw_id:
                        self._add(bot_id, kind, raw_id)

        logger.info(
            f"已加载 {len(self._index)} 个 QQ ID 来源记录，"
            f"涉及 {len(self.bots)} 个 bot 账号"
        )
        # 加载过程不算修改
        self._dirty = False

    def save(self) -> None:
        """把当前数据写回磁盘；bot 与列表均排序，保持人工可读。"""
        self.ensure_loaded()
        data: dict[str, Any] = {"_version": ORIGIN_FILE_VERSION}
        for bot_id in sorted(self.bots):
            entry = self.bots[bot_id]
            data[bot_id] = {
                USERS_KEY: sorted(entry[USERS_KEY]),
                GROUPS_KEY: sorted(entry[GROUPS_KEY]),
            }
        directory = os.path.dirname(self.config_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        self._dirty = False

    @property
    def is_dirty(self) -> bool:
        """是否存在尚未落盘的修改。"""
        return self._dirty

    def save_if_dirty(self) -> bool:
        """仅在存在未落盘修改时保存；返回是否执行了保存。"""
        self.ensure_loaded()
        if not self._dirty:
            return False
        self.save()
        return True

    # ═══════════════════════════════════════════════════
    #  记录
    # ═══════════════════════════════════════════════════

    def _add(self, bot_id: str, kind: str, raw_id: str) -> bool:
        """加入内存并更新反向索引；返回是否有变化。不落盘，但会标记 dirty。"""
        entry = self.bots.setdefault(bot_id, {USERS_KEY: set(), GROUPS_KEY: set()})
        ids = entry[kind]
        if raw_id in ids:
            return False
        ids.add(raw_id)
        self._dirty = True

        bot_ids = self._index.setdefault(raw_id, [])
        if bot_id not in bot_ids:
            bot_ids.append(bot_id)
            bot_ids.sort()
            if len(bot_ids) > 1:
                logger.warning(f"QQ ID {raw_id} 同时来自多个 bot 账号: {bot_ids}")
        return True

    def record_user(self, raw_id: str, bot_id: str) -> bool:
        """记录一个用户级 ID 的来源；修改只标记 dirty，由自动保存落盘。"""
        self.ensure_loaded()
        return self._add(bot_id, USERS_KEY, raw_id)

    def record_group(self, raw_id: str, bot_id: str) -> bool:
        """记录一个群级 ID 的来源；修改只标记 dirty，由自动保存落盘。"""
        self.ensure_loaded()
        return self._add(bot_id, GROUPS_KEY, raw_id)

    def bulk_record(
        self,
        bot_id: str,
        user_ids: set[str] | list[str],
        group_ids: set[str] | list[str],
    ) -> tuple[list[str], list[str]]:
        """批量记录（供回填使用），只在最后落盘一次，返回实际新增的 ID。"""
        self.ensure_loaded()
        added_users = [
            raw_id
            for raw_id in sorted(set(user_ids))
            if self._add(bot_id, USERS_KEY, raw_id)
        ]
        added_groups = [
            raw_id
            for raw_id in sorted(set(group_ids))
            if self._add(bot_id, GROUPS_KEY, raw_id)
        ]
        if added_users or added_groups:
            self.save()
        return added_users, added_groups

    # ═══════════════════════════════════════════════════
    #  查询
    # ═══════════════════════════════════════════════════

    def get_bot_ids(self, raw_id: str) -> list[str]:
        self.ensure_loaded()
        return list(self._index.get(raw_id, []))

    def get_bot_id(self, raw_id: str) -> str | None:
        bot_ids = self.get_bot_ids(raw_id)
        return bot_ids[0] if bot_ids else None

    def stats(self) -> dict[str, dict[str, int]]:
        self.ensure_loaded()
        return {
            bot_id: {
                USERS_KEY: len(entry[USERS_KEY]),
                GROUPS_KEY: len(entry[GROUPS_KEY]),
            }
            for bot_id, entry in sorted(self.bots.items())
        }


_ORIGIN_STORE: QQBotOriginStore | None = None


def get_origin_store() -> QQBotOriginStore:
    global _ORIGIN_STORE
    if _ORIGIN_STORE is None:
        _ORIGIN_STORE = QQBotOriginStore()
    return _ORIGIN_STORE


def set_origin_store(store: QQBotOriginStore | None) -> None:
    """替换全局单例（测试用）。"""
    global _ORIGIN_STORE
    _ORIGIN_STORE = store
