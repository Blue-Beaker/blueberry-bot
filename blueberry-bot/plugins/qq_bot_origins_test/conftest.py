"""qq_bot_origins 测试辅助。

插件的 ``__init__.py`` 会调用 ``nonebot.require()`` 并注册指令 / 事件预处理器，
必须在 nonebot 初始化之后才能导入。测试放在插件包**外面**的同级目录，并用同名
合成包直接加载纯逻辑模块（``store`` / ``backfill``），从而不执行插件
``__init__.py``，使单元测试不依赖 nonebot 运行时。
"""

import sys
import types
from pathlib import Path

_PLUGIN_DIR = Path(__file__).resolve().parents[1] / "qq_bot_origins"
_PACKAGE_NAME = "_qq_bot_origins_for_test"

if _PACKAGE_NAME not in sys.modules:
    package = types.ModuleType(_PACKAGE_NAME)
    package.__path__ = [str(_PLUGIN_DIR)]  # type: ignore[attr-defined]
    sys.modules[_PACKAGE_NAME] = package
