"""qq_bot_origins — 记录 QQ 原始 ID 来自哪个 bot 账号。

本插件是纯附加功能：

- 不改动 bbot_api 的 ID 解析逻辑，也不改变任何现有 ID 的格式；
- 通过事件预处理器自动记录 QQ C2C / 群消息中出现的 ``qquser_*`` 与
  ``qqgroup_*`` ID 的来源 bot 账号（``bot.self_id``，即 AppID）；
- 事件记录只标记 dirty，由 APScheduler 每 10 秒自动落盘，关闭时补一次；
- 提供 SUPERUSER 指令 ``qqorigin`` 用于查看来源、统计与历史回填。

数据文件：``config/qq_bot_origins.json``（结构见 ``store.py``）。
"""

from __future__ import annotations

from nonebot import get_bots, get_driver, logger, on_command, require
from nonebot.adapters import Bot, Event, Message
from nonebot.adapters.qq import (
    Bot as QQBot,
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
from .store import QQBotOriginStore, get_origin_store

driver = get_driver()

# 自动保存间隔（秒）；事件记录只标记 dirty，由该任务定期落盘
AUTOSAVE_INTERVAL_SECONDS = 10


# ═══════════════════════════════════════════════════
#  生命周期
# ═══════════════════════════════════════════════════

@driver.on_startup
async def _load_qq_bot_origins() -> None:
    get_origin_store().load()


@driver.on_shutdown
async def _save_qq_bot_origins() -> None:
    get_origin_store().save_if_dirty()


def _autosave_qq_bot_origins() -> None:
    get_origin_store().save_if_dirty()


scheduler.add_job(
    _autosave_qq_bot_origins,
    "interval",
    seconds=AUTOSAVE_INTERVAL_SECONDS,
    id="QQ_BOT_ORIGINS_AUTOSAVE",
    misfire_grace_time=AUTOSAVE_INTERVAL_SECONDS,
)


# ═══════════════════════════════════════════════════
#  事件记录
# ═══════════════════════════════════════════════════

@event_preprocessor
async def _record_qq_bot_origin(bot: Bot, event: Event) -> None:
    """记录 QQ 消息事件中出现的 ID 来源。"""
    if not isinstance(bot, QQBot) or not isinstance(event, QQMessageEvent):
        return
    try:
        store = get_origin_store()
        store.record_user(get_raw_user_id(event), bot.self_id)
        if isinstance(event, QQGroupMessageCreateEvent):
            store.record_group(get_raw_id(event), bot.self_id)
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
    "qqorigin                 - 查看当前会话 ID 的来源 bot\n"
    "qqorigin info            - 同上\n"
    "qqorigin info <ID>       - 查询指定 ID 的来源 bot\n"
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


async def _handle_current(event: Event, store: QQBotOriginStore) -> None:
    user_id = get_raw_user_id(event)
    lines = [f"用户 ID: {user_id}", f"  {_format_origin(user_id, store)}"]
    if isinstance(event, QQGroupMessageCreateEvent):
        group_id = get_raw_id(event)
        lines.append(f"群组 ID: {group_id}")
        lines.append(f"  {_format_origin(group_id, store)}")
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

    result = backfill_module.backfill(store, bot_id)
    store.save_if_dirty()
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
            await qqorigin_cmd.finish(
                f"ID: {raw_id}\n{_format_origin(raw_id, store)}"
            )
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
        await qqorigin_cmd.finish("\n".join(lines))
    elif action == "backfill":
        await _handle_backfill(cmd_args[1:], store)
    else:
        await qqorigin_cmd.finish(_USAGE)
