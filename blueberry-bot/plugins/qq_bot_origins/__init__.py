"""qq_bot_origins — 记录 QQ 原始 ID 来自哪个 bot 账号。

本插件是纯附加功能：

- 不改动 bbot_api 的 ID 解析逻辑，也不改变任何现有 ID 的格式；
- 仅当消息指向本 bot（@本 bot 或以命令前缀开头执行指令）时，才记录
  QQ C2C / 群消息中出现的 ``qquser_*`` 与 ``qqgroup_*`` ID 的来源 bot 账号
  （``bot.self_id``，即 AppID）；
- 记录用户时一并记录 ``author.username`` 昵称；
- 群名称未记录时，在 bot 进群或群内首次指令/@ 时调用接口获取
  群名称、简介、人数和加入时间；
- 事件记录只标记 dirty，由 APScheduler 每 10 秒自动落盘，关闭时补一次；
- 提供 SUPERUSER 指令 ``qqorigin`` 用于查看来源、统计与历史回填。

数据文件：默认 ``config/qq_bot_origins.json``；设置环境变量
``QQ_ORIGIN_GZIP=true`` 后使用 ``config/qq_bot_origins.json.gz``。
两种格式会在启动时自动互相转换。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from nonebot import get_bots, get_driver, get_plugin_config, logger, on_command, require
from nonebot.adapters import Bot, Event, Message
from nonebot.adapters.qq import (
    Bot as QQBot,
    GroupAddRobotEvent as QQGroupAddRobotEvent,
    GroupMessageCreateEvent as QQGroupMessageCreateEvent,
    MessageEvent as QQMessageEvent,
)
from nonebot.message import event_preprocessor
from nonebot.params import CommandArg
from nonebot.permission import SUPERUSER

require("bbot_api")
require("bbot_help")
require("nonebot_plugin_apscheduler")

from nonebot_plugin_apscheduler import scheduler

from ..bbot_api import get_raw_id, get_raw_user_id
from ..bbot_help import SUPERUSER_HELP_REGISTRY

from . import backfill as backfill_module
from .config import Config
from .group_info import fetch_and_record_group_info
from .store import QQBotOriginStore, get_origin_store, set_origin_store

plugin_config = get_plugin_config(Config)

# 按配置创建全局存储：默认普通 JSON，QQ_ORIGIN_GZIP=true 时使用 gzip
set_origin_store(QQBotOriginStore(compress=plugin_config.qq_origin_gzip))

driver = get_driver()

# 自动保存间隔（秒）；事件记录只标记 dirty，由该任务定期落盘
AUTOSAVE_INTERVAL_SECONDS = 10


# ═══════════════════════════════════════════════════
#  生命周期
# ═══════════════════════════════════════════════════

@driver.on_startup
async def _load_qq_bot_origins() -> None:
    store = get_origin_store()
    store.load()
    logger.info(
        f"QQ ID 来源存储: {store.config_path} "
        f"({'gzip' if store.compress else '普通 JSON'})"
    )


@driver.on_shutdown
async def _save_qq_bot_origins() -> None:
    try:
        get_origin_store().save_if_dirty()
    except Exception as e:
        logger.warning(f"关闭时保存 QQ ID 来源失败: {e}")


def _autosave_qq_bot_origins() -> None:
    try:
        get_origin_store().save_if_dirty()
    except Exception as e:
        logger.warning(f"自动保存 QQ ID 来源失败: {e}")


scheduler.add_job(
    _autosave_qq_bot_origins,
    "interval",
    seconds=AUTOSAVE_INTERVAL_SECONDS,
    id="QQ_BOT_ORIGINS_AUTOSAVE",
    misfire_grace_time=AUTOSAVE_INTERVAL_SECONDS,
)


# 群信息获取失败后的重试冷却（秒）
GROUP_INFO_RETRY_SECONDS = 10 * 60

# (bot_id, raw_group_id) -> 上次尝试获取群信息的时间
_group_info_attempts: dict[tuple[str, str], float] = {}
_group_info_tasks: set[asyncio.Task[Any]] = set()


def _schedule_group_info(
    bot: QQBot,
    store: QQBotOriginStore,
    raw_group_id: str,
    group_openid: str,
    joined_at_hint: str | None = None,
) -> None:
    """群名称未记录时，异步获取群信息（带失败冷却）。"""
    if not store.needs_group_info(raw_group_id, bot.self_id):
        return
    attempt_key = (bot.self_id, raw_group_id)
    now = time.monotonic()
    if now - _group_info_attempts.get(attempt_key, 0.0) < GROUP_INFO_RETRY_SECONDS:
        return
    _group_info_attempts[attempt_key] = now
    task = asyncio.create_task(
        fetch_and_record_group_info(
            bot, store, raw_group_id, group_openid, joined_at_hint
        )
    )
    _group_info_tasks.add(task)
    task.add_done_callback(_group_info_tasks.discard)


# ═══════════════════════════════════════════════════
#  事件记录
# ═══════════════════════════════════════════════════

def _is_command_message(event: Event) -> bool:
    """消息是否以命令前缀开头（即执行指令）。"""
    command_start = driver.config.command_start
    if not command_start:
        return False
    text = event.get_plaintext().lstrip()
    return bool(text) and text.startswith(tuple(command_start))


def _should_record(event: QQMessageEvent) -> bool:
    """仅在消息指向本 bot（@本 bot 或执行指令）时记录。"""
    return event.is_tome() or _is_command_message(event)


def _get_author_nickname(event: QQMessageEvent) -> str | None:
    author = getattr(event, "author", None)
    nickname = getattr(author, "username", None)
    if isinstance(nickname, str):
        nickname = nickname.strip()
        if nickname:
            return nickname
    return None


@event_preprocessor
async def _record_qq_bot_origin(bot: Bot, event: Event) -> None:
    """记录指向本 bot 的 QQ ID 来源、用户昵称与群信息。"""
    if not isinstance(bot, QQBot):
        return
    store = get_origin_store()

    # bot 进群：记录群来源，并拉取群信息（joined_at 用事件时间兜底）
    if isinstance(event, QQGroupAddRobotEvent):
        raw_group_id = "qqgroup_" + event.group_openid
        store.record_group(raw_group_id, bot.self_id)
        _schedule_group_info(
            bot,
            store,
            raw_group_id,
            event.group_openid,
            event.timestamp.isoformat(),
        )
        return

    if not isinstance(event, QQMessageEvent):
        return
    if not _should_record(event):
        return
    try:
        user_id = get_raw_user_id(event)
        store.record_user(user_id, bot.self_id)
        nickname = _get_author_nickname(event)
        if nickname:
            store.record_nickname(user_id, bot.self_id, nickname)
        if isinstance(event, QQGroupMessageCreateEvent):
            raw_group_id = get_raw_id(event)
            store.record_group(raw_group_id, bot.self_id)
            _schedule_group_info(bot, store, raw_group_id, event.group_openid)
    except Exception as e:  # 记录失败不应影响正常事件处理
        logger.warning(f"记录 QQ ID 来源失败: {e}")


# ═══════════════════════════════════════════════════
#  对外查询 API
# ═══════════════════════════════════════════════════

def get_origin_bot_ids(raw_id: str) -> list[str]:
    """返回某个原始 ID 对应的 bot 账号列表（通常只有一个）。"""
    return get_origin_store().get_bot_ids(raw_id)


def get_origin_bot_id(raw_id: str) -> str | None:
    """返回某个原始 ID 对应的 bot 账号（首个），没有记录时返回 None。"""
    return get_origin_store().get_bot_id(raw_id)


# ═══════════════════════════════════════════════════
#  帮助
# ═══════════════════════════════════════════════════

@SUPERUSER_HELP_REGISTRY.addHelpFunc
def _qqorigin_help() -> str:
    return "qqorigin 查看/回填 QQ ID 来源"


# ═══════════════════════════════════════════════════
#  qqorigin 指令
# ═══════════════════════════════════════════════════

qqorigin_cmd = on_command("qqorigin", permission=SUPERUSER, priority=1)

_USAGE = (
    "用法:\n"
    "qqorigin                 - 查看当前会话 ID 的来源 bot / 昵称 / 群信息\n"
    "qqorigin flush           - 立即保存记录\n"
    "qqorigin info            - 同上\n"
    "qqorigin info <ID>       - 查询指定 ID 的来源 bot（用户昵称 / 群信息）\n"
    "qqorigin stats           - 按 bot 统计已记录的 ID 数量\n"
    "qqorigin backfill [bot]  - 扫描历史数据，把未记录的 QQ ID 归到指定 bot\n"
    "                           (省略 bot 时必须恰好连接一个 QQ bot)\n"
    "qqorigin help            - 显示本帮助"
)


def _format_origin(raw_id: str, store: QQBotOriginStore) -> str:
    bot_ids = store.get_bot_ids(raw_id)
    if bot_ids:
        return f"来源 bot: {', '.join(bot_ids)}"
    return "来源 bot: 未记录"


def _format_nickname(raw_id: str, store: QQBotOriginStore) -> str:
    nickname = store.get_nickname(raw_id)
    return f"昵称: {nickname}" if nickname else "昵称: 未记录"


def _format_group(raw_id: str, store: QQBotOriginStore) -> list[str]:
    entry = store.get_group_entry(raw_id)
    if not entry:
        return ["群信息: 未记录"]
    lines: list[str] = []
    if entry.get("name"):
        lines.append(f"群名: {entry['name']}")
    if entry.get("description"):
        lines.append(f"简介: {entry['description']}")
    if entry.get("member_count") is not None:
        lines.append(f"人数: {entry['member_count']}")
    if entry.get("joined_at"):
        lines.append(f"加入时间: {entry['joined_at']}")
    return lines or ["群信息: 未记录"]


async def _handle_current(event: Event, store: QQBotOriginStore) -> None:
    user_id = get_raw_user_id(event)
    lines = [
        f"用户 ID: {user_id}",
        f"  {_format_origin(user_id, store)}",
        f"  {_format_nickname(user_id, store)}",
    ]
    if isinstance(event, QQGroupMessageCreateEvent):
        group_id = get_raw_id(event)
        lines.append(f"群组 ID: {group_id}")
        lines.append(f"  {_format_origin(group_id, store)}")
        for line in _format_group(group_id, store):
            lines.append(f"  {line}")
    elif isinstance(event, QQMessageEvent):
        lines.append("会话类型: 私聊")
    else:
        lines.append("当前事件不是 QQ 消息事件")
    lines.append("使用 qqorigin help 查看全部用法")
    await qqorigin_cmd.finish("\n".join(lines))


async def _handle_backfill(extra_args: list[str], store: QQBotOriginStore) -> None:
    if extra_args:
        bot_id = extra_args[0]
    else:
        qq_bots = [b for b in get_bots().values() if isinstance(b, QQBot)]
        if len(qq_bots) != 1:
            connected = ", ".join(b.self_id for b in qq_bots) or "无"
            await qqorigin_cmd.finish(
                "请指定要回填到的 bot 账号。\n"
                f"当前连接的 QQ bot: {connected}"
            )
        bot_id = qq_bots[0].self_id

    try:
        result = backfill_module.backfill(store, bot_id)
        store.save_if_dirty()
    except Exception as e:
        await qqorigin_cmd.finish(f"回填失败: {e}")
    lines = [
        f"回填完成 (bot {bot_id}):",
        f"  新增 users: {len(result.added_users)}",
        f"  新增 groups: {len(result.added_groups)}",
        f"  跳过(已存在): {result.skipped}",
        f"  冲突(已属于其它 bot): {len(result.conflicts)}",
    ]
    if result.conflicts:
        preview = result.conflicts[:10]
        lines.append("冲突明细(最多显示 10 条):")
        for raw_id, bots in preview:
            lines.append(f"  {raw_id} -> {', '.join(bots)}")
        if len(result.conflicts) > len(preview):
            lines.append(f"  ... 其余 {len(result.conflicts) - len(preview)} 条省略")
    await qqorigin_cmd.finish("\n".join(lines))


@qqorigin_cmd.handle()
async def _(bot: Bot, event: Event, args: Message = CommandArg()) -> None:
    store = get_origin_store()
    cmd_args = args.extract_plain_text().strip().split()

    if not cmd_args:
        await _handle_current(event, store)
        return

    action = cmd_args[0]

    if action in ("info", "show"):
        if len(cmd_args) >= 2:
            raw_id = cmd_args[1]
            lines = [f"ID: {raw_id}", f"  {_format_origin(raw_id, store)}"]
            if raw_id.startswith("qquser_"):
                lines.append(f"  {_format_nickname(raw_id, store)}")
            elif raw_id.startswith("qqgroup_"):
                for line in _format_group(raw_id, store):
                    lines.append(f"  {line}")
            await qqorigin_cmd.finish("\n".join(lines))
        await _handle_current(event, store)
    elif action == "stats":
        stats = store.stats()
        if not stats:
            await qqorigin_cmd.finish("暂无 QQ ID 来源记录")
        lines = ["QQ ID 来源统计:"]
        for bot_id, counts in stats.items():
            lines.append(
                f"  {bot_id}: users {counts['users']}, groups {counts['groups']}"
            )
        lines.append(f"昵称记录: {store.nickname_count}")
        lines.append(f"群信息记录: {store.group_info_count}")
        await qqorigin_cmd.finish("\n".join(lines))
    elif action == "flush":
        store.save_if_dirty()
        await qqorigin_cmd.finish(f"已保存记录.")
        
    elif action == "backfill":
        await _handle_backfill(cmd_args[1:], store)
    else:
        await qqorigin_cmd.finish(_USAGE)
