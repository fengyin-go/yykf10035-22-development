"""数据仓库：给每个业务模块准备一份可筛选、可流转的数据，并把变更快照落盘。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
数据以 JSON 快照持久化到 settings.data_file：
- 首次启动且无快照时，使用 app/seed.py 的示例数据初始化；
- 每次写操作后原子落盘（先写临时文件再替换）；
- 服务重启后从快照恢复，证据交割等进行中的流程可凭原编号继续。
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from app.config import settings
from app.seed import SEED_ROWS


class Store:
    def __init__(self, data_file: str | os.PathLike[str] | None = None) -> None:
        self._lock = threading.RLock()
        self._data_file = Path(data_file) if data_file else settings.data_file
        self._tables: dict[str, list[dict[str, Any]]] = {}
        self.reload()

    # ------------------------------------------------------------------ 装载/落盘
    def reload(self) -> None:
        """从持久化快照恢复数据；快照缺失或损坏时回退到种子数据并立即落盘。"""
        with self._lock:
            loaded = self._read_snapshot()
            if loaded is None:
                self._tables = {
                    name: [dict(row) for row in rows]
                    for name, rows in SEED_ROWS.items()
                }
                self._write_snapshot_locked()
            else:
                self._tables = loaded

    def _read_snapshot(self) -> dict[str, list[dict[str, Any]]] | None:
        try:
            with self._data_file.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, OSError):
            # 快照损坏不阻断启动：改名留档后回退种子，避免坏文件反复触发。
            try:
                self._data_file.rename(
                    self._data_file.with_suffix(self._data_file.suffix + ".corrupt")
                )
            except OSError:
                pass
            return None
        if not isinstance(payload, dict):
            return None
        tables: dict[str, list[dict[str, Any]]] = {}
        for name, rows in payload.items():
            if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
                tables[name] = rows
        return tables

    def save(self) -> None:
        """把当前全部表快照落盘，供服务重启后恢复原进度。"""
        with self._lock:
            self._write_snapshot_locked()

    def _write_snapshot_locked(self) -> None:
        self._data_file.parent.mkdir(parents=True, exist_ok=True)
        snapshot = copy.deepcopy(self._tables)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".store-", suffix=".tmp", dir=str(self._data_file.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(snapshot, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self._data_file)
        except OSError:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # ------------------------------------------------------------------ 基础访问
    def module_names(self) -> list[str]:
        with self._lock:
            return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        with self._lock:
            return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def next_id(self, module: str) -> int:
        return max((int(row.get("id", 0)) for row in self.rows(module)), default=0) + 1

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
