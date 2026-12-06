# qq_bot_origins_test

本目录是 `qq_bot_origins` 插件的单元测试，**不是 nonebot 插件**。

## 为什么放在插件包外面

`qq_bot_origins/__init__.py` 在导入时调用 `nonebot.require()` 并注册指令 /
事件预处理器，必须在 nonebot 初始化之后才能导入。而 pytest 在收集测试时，会为
测试文件的祖先包执行 `Package.setup` 并导入其 `__init__.py`；如果测试放在
`qq_bot_origins/test/` 里，就会触发插件 `__init__.py`，在未初始化 nonebot 的
测试环境中失败。

因此测试放在插件包外的同级目录，并通过 `conftest.py` 中的合成包直接加载
`store.py` / `backfill.py` 纯逻辑模块，不执行插件 `__init__.py`。

## 注意事项

- 本目录**没有** `__init__.py`，nonebot 的插件扫描（`pkgutil.iter_modules`）
  不会把它当成插件。
- **请不要添加 `__init__.py`**，否则它会被 nonebot 识别为包并作为插件在启动时导入。
