"""后台任务调度：供「数据维护」页的「下载行情 / 校验行情」按钮调用。

用子进程运行 `python -m app.tasks.download|verify`，与双击 bat 完全同一条路径，
避免长任务阻塞接口；同一时间只允许一个任务，状态落盘到 data/_jobs/state.json。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_TAIL_LINES = 40


class JobRunner:
    """单例任务调度器（进程内）。"""

    _instance: "JobRunner | None" = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.log_dir = Path(get_settings().data_dir) / "_jobs"
        self.state_path = self.log_dir / "state.json"
        self._process: subprocess.Popen | None = None
        self._info: dict = self._load()

    @classmethod
    def get(cls) -> "JobRunner":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def start(self, name: str, module: str, args: list[str] | None = None) -> dict:
        if self._running():
            raise RuntimeError("已有任务在运行，请等它结束（可在页面查看进度）")

        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        log_path = self.log_dir / f"{stamp}-{name}.log"
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with open(log_path, "wb") as out:
            self._process = subprocess.Popen(
                [sys.executable, "-m", module, *(args or [])],
                cwd=str(_BACKEND_DIR),
                stdout=out,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=creationflags,
            )
        self._info = {
            "name": name,
            "status": "running",
            "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": None,
            "exit_code": None,
            "log": str(log_path),
            "output": [],
        }
        self._save()
        return self.state()

    def state(self) -> dict:
        if self._process is not None and self._process.poll() is not None:
            code = self._process.returncode
            self._info["status"] = "finished" if code == 0 else "failed"
            self._info["exit_code"] = code
            self._info["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._process = None
            self._save()
            try:
                from app.services.market_sync_service import invalidate_disk_cache

                invalidate_disk_cache()
            except Exception:  # noqa: BLE001
                pass
        lines = self._lines()
        progress, text = _parse_progress(lines)
        if progress is None:
            progress = 100 if self._info.get("status") == "finished" else 0
        return {
            **{key: self._info.get(key) for key in
               ("name", "status", "started_at", "finished_at", "exit_code")},
            "running": self._running(),
            "progress": int(progress),
            "text": text,
            "output": lines[-_TAIL_LINES:],
        }

    # ---- 内部 ----

    def _running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _lines(self) -> list[str]:
        log = self._info.get("log")
        if not log or not Path(log).is_file():
            return []
        text = Path(log).read_text(encoding="utf-8", errors="ignore")
        return [line for line in text.splitlines() if line.strip()]

    def _load(self) -> dict:
        if self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if data.get("status") == "running":
                    data["status"] = "interrupted"
                return data
            except Exception:  # noqa: BLE001
                return {}
        return {}

    def _save(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        payload = {key: value for key, value in self._info.items() if key != "output"}
        self.state_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def _parse_progress(lines: list[str]) -> tuple[int | None, str]:
    """从子进程输出里取最后一条 PROGRESS|i|n|数据集|已处理|总数，换算百分比。"""
    for line in reversed(lines):
        if not line.startswith("PROGRESS|"):
            continue
        parts = line.split("|")
        if len(parts) != 6:
            continue
        try:
            index, count, done, total = int(parts[1]), int(parts[2]), int(parts[4]), int(parts[5])
        except ValueError:
            continue
        ratio = done / total if total else 0
        percent = ((index - 1) + min(1.0, ratio)) / max(1, count) * 100
        text = f"{parts[3]} {done}/{total}（第 {index}/{count} 个数据集）"
        return max(0, min(100, int(percent))), text
    return None, ""
