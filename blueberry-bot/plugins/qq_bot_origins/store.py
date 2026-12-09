"""QQ bot ID 来源存储。

记录每个 QQ 原始 ID（``qquser_*`` / ``qqgroup_*``）来自哪个 QQ bot 账号
（``bot.self_id``，即 ``QQ_BOTS`` 配置中的 AppID），以及用户昵称、群信息。

存储默认使用普通 JSON：``config/qq_bot_origins.json``；配置
``qq_origin_gzip=true`` 后改为 gzip：``config/qq_bot_origins.json.gz``。
两种格式会在启动时自动互相转换（读取任一存在的格式，保存为当前配置的格式，
并删除另一种格式的旧文件）。

文件结构（解压后）::

    {
      "_version": 4,
      "1904627040": {
        "users": {
          "qquser_...": {"nickname": "昵称"}
        },
        "groups": {
          "qqgroup_...": {
            "name": "群名称",
            "description": "群简介",
            "member_count": 42,
            "joined_at": "2026-01-01T00:00:00+08:00"
          }
        }
      }
    }

内存中除了按 bot 分组的数据外，还维护 ``raw_id -> [bot_id]`` 的反向索引，
供查询使用。正常情况下一个 raw_id 只对应一个 bot；若出现多个会记录 warning。

修改只标记 ``is_dirty``，由调用方通过 ``save_if_dirty()``（定时自动保存）或
``save()`` 落盘；``load()`` / ``save()`` 之后 ``is_dirty`` 为 False。

兼容旧版本：
- v1/v2：``users`` / ``groups`` 为 ID 列表，昵称在顶层 ``nicknames``；
- v3：在 v2 基础上增加顶层 ``group_info``（群名称/简介/人数）。
加载时会把这些旧字段迁移到 v4 的嵌套结构中。
"""

from __future__ import annotations

import gzip
import json
import os
from typing import Any

from nonebot import logger

ORIGIN_FILE_VERSION = 4
USERS_KEY = "users"
GROUPS_KEY = "groups"
# 以下为旧版字段，仅用于读取迁移
NICKNAMES_KEY = "nicknames"
GROUP_INFO_KEY = "group_info"
_DEFAULT_PATH = "config/qq_bot_origins.json"


class QQBotOriginStore:
    """QQ ID 来源存储，数据按 bot 账号分组。"""

    def __init__(
        self,
        config_path: str = _DEFAULT_PATH,
        compress: bool = False,
    ) -> None:
        # 兼容直接传 .gz 路径的用法
        if config_path.endswith(".gz"):
            compress = True
            config_path = config_path[: -len(".gz")]

        self.base_path = config_path
        self.compress = compress
        # 当前配置应使用的文件
        self.config_path = f"{config_path}.gz" if compress else config_path
        # 另一种格式的文件（用于读取/转换后清理）
        self.other_path = config_path if compress else f"{config_path}.gz"

        # bot_id -> {"users": {raw_id: meta}, "groups": {raw_id: meta}}
        self.bots: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
        # raw_id -> [bot_id]（已排序）
        self._index: dict[str, list[str]] = {}
        self._loaded = False
        # 是否存在尚未落盘的修改
        self._dirty = False
        # 是否存在需要转换/清理的另一格式文件
        self._needs_migration = False

    # ═══════════════════════════════════════════════════
    #  加载 / 保存
    # ═══════════════════════════════════════════════════

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()

    @staticmethod
    def _read_file(path: str) -> Any:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def _add(
        self,
        bot_id: str,
        kind: str,
        raw_id: str,
        meta: dict[str, Any] | None = None,
    ) -> bool:
        """加入内存并更新反向索引；返回是否有变化。不落盘，但会标记 dirty。"""
        entries = self.bots.setdefault(
            bot_id, {USERS_KEY: {}, GROUPS_KEY: {}}
        )
        bucket = entries[kind]
        if raw_id in bucket:
            return False
        bucket[raw_id] = dict(meta or {})
        self._dirty = True

        bot_ids = self._index.setdefault(raw_id, [])
        if bot_id not in bot_ids:
            bot_ids.append(bot_id)
            bot_ids.sort()
            if len(bot_ids) > 1:
                logger.warning(f"QQ ID {raw_id} 同时来自多个 bot 账号: {bot_ids}")
        return True

    def _apply_nickname(self, raw_id: str, nickname: str) -> None:
        """把旧版顶层昵称写入所有包含该用户记录的 bot。"""
        for bot_id in self._index.get(raw_id, []):
            entry = self.bots[bot_id][USERS_KEY].get(raw_id)
            if entry is not None:
                entry["nickname"] = nickname

    def _apply_group_info(self, raw_id: str, meta: dict[str, Any]) -> None:
        """把旧版顶层群信息写入所有包含该群记录的 bot。"""
        for bot_id in self._index.get(raw_id, []):
            entry = self.bots[bot_id][GROUPS_KEY].get(raw_id)
            if entry is not None:
                entry.update(meta)

    def load(self) -> None:
        """从磁盘加载；文件缺失或损坏时按空库处理，不阻塞启动。"""
        self._loaded = True
        self.bots = {}
        self._index = {}
        self._dirty = False
        self._needs_migration = False

        data: Any = None
        source: str | None = None
        for path in (self.config_path, self.other_path):
            if not os.path.exists(path):
                continue
            try:
                data = self._read_file(path)
                source = path
                break
            except (OSError, json.JSONDecodeError) as e:
                logger.warning(f"读取 QQ ID 来源文件 {path} 失败: {e}")

        if source is None:
            return
        if source != self.config_path:
            self._needs_migration = True
            logger.info(
                f"当前配置为 {'gzip' if self.compress else '普通 JSON'}，"
                f"检测到另一格式文件 {source}，将读取并转换为配置格式"
            )

        if data is None:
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

        for key, entry in data.items():
            if key.startswith("_") or key in (NICKNAMES_KEY, GROUP_INFO_KEY):
                continue
            if not isinstance(entry, dict):
                continue
            for kind in (USERS_KEY, GROUPS_KEY):
                values = entry.get(kind, {})
                if isinstance(values, dict):
                    for raw_id, meta in values.items():
                        if isinstance(raw_id, str) and raw_id:
                            self._add(
                                key,
                                kind,
                                raw_id,
                                meta if isinstance(meta, dict) else {},
                            )
                elif isinstance(values, list):  # v1/v2/v3
                    for raw_id in values:
                        if isinstance(raw_id, str) and raw_id:
                            self._add(key, kind, raw_id, {})

        # 旧版顶层昵称 -> users[raw_id].nickname
        raw_nicknames = data.get(NICKNAMES_KEY, {})
        if isinstance(raw_nicknames, dict):
            for raw_id, nickname in raw_nicknames.items():
                if isinstance(raw_id, str) and isinstance(nickname, str):
                    nickname = nickname.strip()
                    if raw_id and nickname:
                        self._apply_nickname(raw_id, nickname)

        # 旧版顶层群信息 -> groups[raw_id]
        raw_group_info = data.get(GROUP_INFO_KEY, {})
        if isinstance(raw_group_info, dict):
            for raw_id, info in raw_group_info.items():
                if not isinstance(raw_id, str) or not isinstance(info, dict):
                    continue
                meta: dict[str, Any] = {}
                name = info.get("name")
                if isinstance(name, str) and name.strip():
                    meta["name"] = name.strip()
                description = info.get("description")
                if isinstance(description, str) and description.strip():
                    meta["description"] = description.strip()
                member_count = info.get("member_count")
                if isinstance(member_count, int):
                    meta["member_count"] = member_count
                if meta:
                    self._apply_group_info(raw_id, meta)

        # 旧版结构或旧字段需要重写为当前版本
        if version < ORIGIN_FILE_VERSION or NICKNAMES_KEY in data or GROUP_INFO_KEY in data:
            self._needs_migration = True

        # 加载过程不算修改
        self._dirty = False
        nickname_count = sum(
            1
            for bots in self.bots.values()
            for meta in bots[USERS_KEY].values()
            if meta.get("nickname")
        )
        group_info_count = sum(
            1
            for bots in self.bots.values()
            for meta in bots[GROUPS_KEY].values()
            if meta.get("name")
        )
        logger.info(
            f"已加载 {len(self._index)} 个 QQ ID 来源记录，"
            f"{nickname_count} 个昵称，{group_info_count} 个群信息，"
            f"涉及 {len(self.bots)} 个 bot 账号"
        )

        # 两种格式同时存在时也顺手清理另一种
        if os.path.exists(self.other_path):
            self._needs_migration = True

        if self._needs_migration:
            try:
                self.save()
                logger.info("QQ ID 来源文件已转换为当前配置的格式/版本")
            except Exception as e:  # 转换失败不应阻塞启动
                logger.warning(f"转换 QQ ID 来源文件格式失败: {e}")

    def save(self) -> None:
        """把当前数据写回当前配置的格式；bot 与列表均排序，保持可读。"""
        self.ensure_loaded()
        data: dict[str, Any] = {"_version": ORIGIN_FILE_VERSION}
        for bot_id in sorted(self.bots):
            bots = self.bots[bot_id]
            data[bot_id] = {
                USERS_KEY: {
                    raw_id: dict(sorted(meta.items()))
                    for raw_id, meta in sorted(bots[USERS_KEY].items())
                },
                GROUPS_KEY: {
                    raw_id: dict(sorted(meta.items()))
                    for raw_id, meta in sorted(bots[GROUPS_KEY].items())
                },
            }

        directory = os.path.dirname(self.config_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        if self.compress:
            with gzip.open(self.config_path, "wt", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        else:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        self._dirty = False
        self._remove_other_file()

    def _remove_other_file(self) -> None:
        """成功写入当前格式后，删除另一格式的旧文件。"""
        if os.path.exists(self.other_path):
            try:
                os.remove(self.other_path)
                logger.info(f"已删除另一格式的来源文件 {self.other_path}")
            except OSError as e:
                logger.warning(
                    f"删除另一格式来源文件失败，可手动删除 {self.other_path}: {e}"
                )
        self._needs_migration = False

    @property
    def is_dirty(self) -> bool:
        """是否存在尚未落盘的修改。"""
        return self._dirty

    def save_if_dirty(self) -> bool:
        """仅在存在未落盘修改（或待转换旧文件）时保存；返回是否执行了保存。"""
        self.ensure_loaded()
        if not self._dirty and not self._needs_migration:
            return False
        self.save()
        return True

    # ═══════════════════════════════════════════════════
    #  记录
    # ═══════════════════════════════════════════════════

    def record_user(self, raw_id: str, bot_id: str) -> bool:
        """记录一个用户级 ID 的来源；修改只标记 dirty，由自动保存落盘。"""
        self.ensure_loaded()
        return self._add(bot_id, USERS_KEY, raw_id)

    def record_group(self, raw_id: str, bot_id: str) -> bool:
        """记录一个群级 ID 的来源；修改只标记 dirty，由自动保存落盘。"""
        self.ensure_loaded()
        return self._add(bot_id, GROUPS_KEY, raw_id)

    def record_nickname(self, raw_id: str, bot_id: str, nickname: str) -> bool:
        """记录/更新已记录用户的昵称；用户不存在时不创建。"""
        self.ensure_loaded()
        nickname = nickname.strip()
        if not raw_id or not nickname:
            return False
        entry = self.bots.get(bot_id, {}).get(USERS_KEY, {}).get(raw_id)
        if entry is None:
            return False
        if entry.get("nickname") == nickname:
            return False
        entry["nickname"] = nickname
        self._dirty = True
        return True

    def needs_group_info(self, raw_id: str, bot_id: str) -> bool:
        """该群是否还没有记录名称（需要调用接口获取群信息）。"""
        self.ensure_loaded()
        entry = self.bots.get(bot_id, {}).get(GROUPS_KEY, {}).get(raw_id)
        return not (entry and entry.get("name"))

    def record_group_info(
        self,
        raw_id: str,
        bot_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        member_count: int | None = None,
        joined_at: str | None = None,
    ) -> bool:
        """记录/更新群名称、简介、人数、加入时间；修改只标记 dirty。"""
        self.ensure_loaded()
        entry = self.bots.get(bot_id, {}).get(GROUPS_KEY, {}).get(raw_id)
        if entry is None:
            self._add(bot_id, GROUPS_KEY, raw_id)
            entry = self.bots[bot_id][GROUPS_KEY][raw_id]

        changed = False
        for key, value in (
            ("name", name),
            ("description", description),
            ("member_count", member_count),
            ("joined_at", joined_at),
        ):
            if value is None:
                continue
            if isinstance(value, str):
                value = value.strip()
                if not value:
                    continue
            if entry.get(key) != value:
                entry[key] = value
                changed = True
        if changed:
            self._dirty = True
        return changed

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

    def _find_entry(self, raw_id: str, kind: str) -> dict[str, Any] | None:
        self.ensure_loaded()
        for bot_id in self._index.get(raw_id, []):
            entry = self.bots.get(bot_id, {}).get(kind, {}).get(raw_id)
            if entry is not None:
                return entry
        return None

    def get_user_entry(self, raw_id: str) -> dict[str, Any] | None:
        """返回用户元数据（昵称等）的副本。"""
        entry = self._find_entry(raw_id, USERS_KEY)
        return dict(entry) if entry is not None else None

    def get_group_entry(self, raw_id: str) -> dict[str, Any] | None:
        """返回群元数据（名称/简介/人数/加入时间）的副本。"""
        entry = self._find_entry(raw_id, GROUPS_KEY)
        return dict(entry) if entry is not None else None

    def get_bot_ids(self, raw_id: str) -> list[str]:
        self.ensure_loaded()
        return list(self._index.get(raw_id, []))

    def get_bot_id(self, raw_id: str) -> str | None:
        bot_ids = self.get_bot_ids(raw_id)
        return bot_ids[0] if bot_ids else None

    def get_nickname(self, raw_id: str) -> str | None:
        entry = self.get_user_entry(raw_id)
        return entry.get("nickname") if entry else None

    @property
    def nickname_count(self) -> int:
        self.ensure_loaded()
        return sum(
            1
            for bots in self.bots.values()
            for meta in bots[USERS_KEY].values()
            if meta.get("nickname")
        )

    @property
    def group_info_count(self) -> int:
        self.ensure_loaded()
        return sum(
            1
            for bots in self.bots.values()
            for meta in bots[GROUPS_KEY].values()
            if meta.get("name")
        )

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
