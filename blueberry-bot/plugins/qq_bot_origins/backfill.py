"""历史 QQ ID 来源回填。

扫描项目内已知会持久化 QQ ID 的数据文件，收集形如
``qquser_<32位大写十六进制>`` / ``qqgroup_<32位大写十六进制>`` 的 ID，
把来源库中缺失的那些归到指定 bot 账号。

回填只补缺口：

- 已经记录在目标 bot 下 -> 跳过；
- 已经记录在其它 bot 下 -> 记为冲突，不覆盖；
- 完全没记录 -> 补录。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from nonebot import logger

from .store import QQBotOriginStore

# QQ openid 固定为 32 位大写十六进制
_QQ_ID_PATTERN = re.compile(r"qq(?:user|group)_[0-9A-F]{32}")
QQUSER_PREFIX = "qquser_"

# 项目内可能出现 QQ ID 的数据根目录/文件（相对工作目录）
DEFAULT_SCAN_ROOTS: tuple[str, ...] = (
    "config",
    "savedata",
    "gdguess_data",
    "guess_sessions.json",
)

# 单个文件超过该大小时跳过，避免回填时扫描明显无关的大数据文件
MAX_FILE_SIZE = 10 * 1024 * 1024


@dataclass
class BackfillResult:
    """一次回填的结果。"""

    bot_id: str
    added_users: list[str] = field(default_factory=list)
    added_groups: list[str] = field(default_factory=list)
    skipped: int = 0
    conflicts: list[tuple[str, list[str]]] = field(default_factory=list)

    @property
    def added(self) -> int:
        return len(self.added_users) + len(self.added_groups)


def iter_json_files(roots: Sequence[str | Path]) -> Iterable[Path]:
    """遍历 roots 下的 .json 文件（目录递归，文件直接返回，去重）。"""
    seen: set[Path] = set()
    for root in roots:
        path = Path(root)
        if path.is_dir():
            candidates: Iterable[Path] = path.rglob("*.json")
        elif path.is_file() and path.suffix == ".json":
            candidates = (path,)
        else:
            continue
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved in seen or not candidate.is_file():
                continue
            seen.add(resolved)
            yield candidate


def collect_qq_ids(
    roots: Sequence[str | Path] = DEFAULT_SCAN_ROOTS,
) -> tuple[set[str], set[str]]:
    """扫描数据文件，返回 (用户 ID 集合, 群 ID 集合)。"""
    user_ids: set[str] = set()
    group_ids: set[str] = set()
    for path in iter_json_files(roots):
        try:
            if path.stat().st_size > MAX_FILE_SIZE:
                logger.warning(f"回填跳过过大的文件: {path}")
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError as e:
            logger.warning(f"回填读取文件失败 {path}: {e}")
            continue
        for raw_id in _QQ_ID_PATTERN.findall(text):
            if raw_id.startswith(QQUSER_PREFIX):
                user_ids.add(raw_id)
            else:
                group_ids.add(raw_id)
    return user_ids, group_ids


def backfill(
    store: QQBotOriginStore,
    bot_id: str,
    roots: Sequence[str | Path] = DEFAULT_SCAN_ROOTS,
) -> BackfillResult:
    """把缺失的 QQ ID 来源补录到 bot_id 下。"""
    result = BackfillResult(bot_id=bot_id)
    user_ids, group_ids = collect_qq_ids(roots)

    missing_users: set[str] = set()
    missing_groups: set[str] = set()
    for raw_id in sorted(user_ids):
        existing = store.get_bot_ids(raw_id)
        if not existing:
            missing_users.add(raw_id)
        elif bot_id not in existing:
            result.conflicts.append((raw_id, existing))
        else:
            result.skipped += 1
    for raw_id in sorted(group_ids):
        existing = store.get_bot_ids(raw_id)
        if not existing:
            missing_groups.add(raw_id)
        elif bot_id not in existing:
            result.conflicts.append((raw_id, existing))
        else:
            result.skipped += 1

    result.added_users, result.added_groups = store.bulk_record(
        bot_id, missing_users, missing_groups
    )
    logger.info(
        f"QQ ID 来源回填完成 (bot {bot_id}): "
        f"新增 users {len(result.added_users)} / "
        f"groups {len(result.added_groups)}, "
        f"跳过 {result.skipped}, 冲突 {len(result.conflicts)}"
    )
    return result
