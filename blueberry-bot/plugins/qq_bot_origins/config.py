from pydantic import BaseModel


class Config(BaseModel):
    """qq_bot_origins 插件配置。"""

    qq_origin_gzip: bool = False
    """是否使用 gzip 压缩保存来源文件（默认 False，即普通 JSON）。"""
