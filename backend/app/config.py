"""运行配置：端口、跨域、运行环境。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_data_file() -> Path:
    """证据交割等业务数据的持久化快照位置，可用 APP_DATA_FILE 覆盖。"""
    env_path = os.getenv("APP_DATA_FILE", "").strip()
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parent.parent / "data" / "store.json"


@dataclass(frozen=True)
class Settings:
    app_name: str = "航空气象情报协作台"
    env: str = "local"
    port: int = 8000
    allowed_origins: list[str] = field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ]
    )
    page_size_default: int = 20
    page_size_max: int = 200
    data_file: Path = field(default_factory=_default_data_file)


settings = Settings()
