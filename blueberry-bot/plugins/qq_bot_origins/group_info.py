"""获取并记录 QQ 群信息。

通过 QQ 机器人 API 获取群名称、简介、人数，以及机器人在该群的加入时间：

- ``bot.get_group_info(group_id=...)`` -> ``GroupInfoReturn``
  （``group_name`` / ``group_finger_memo`` / ``group_member_num``）；
- ``bot.get_group_bot_state(group_id=...)`` -> ``GroupBotStateReturn``
  （``joined_at``）。

任一接口失败都不影响主流程，只记录 warning；名称仍为空时会在冷却后重试。
"""

from __future__ import annotations

from typing import Any

from nonebot import logger


async def fetch_and_record_group_info(
    bot: Any,
    store: Any,
    raw_group_id: str,
    group_openid: str,
    joined_at_hint: str | None = None,
) -> bool:
    """获取群信息并写入来源库，返回是否成功记录了群名称。"""
    info = None
    try:
        info = await bot.get_group_info(group_id=group_openid)
    except Exception as e:
        logger.warning(f"获取群信息失败 {raw_group_id}: {e}")

    joined_at = joined_at_hint
    try:
        state = await bot.get_group_bot_state(group_id=group_openid)
        if state is not None and getattr(state, "joined_at", None) is not None:
            joined_at = state.joined_at.isoformat()
    except Exception as e:
        logger.warning(f"获取机器人群状态失败 {raw_group_id}: {e}")

    if info is None:
        return False

    name = getattr(info, "group_name", None)
    description = getattr(info, "group_finger_memo", None)
    member_count = getattr(info, "group_member_num", None)

    store.record_group_info(
        raw_group_id,
        bot.self_id,
        name=name if isinstance(name, str) else None,
        description=description if isinstance(description, str) else None,
        member_count=member_count if isinstance(member_count, int) else None,
        joined_at=joined_at,
    )
    return isinstance(name, str) and bool(name.strip())
