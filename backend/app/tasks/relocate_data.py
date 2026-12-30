"""把数据目录搬到项目之外（项目与数据分离）。

用法（在 backend 目录下）：

    python -m app.tasks.relocate_data E:/tesla_data

做的事：
1. 把当前数据根目录（TESLA_DATA_DIR，默认项目内 data/）下的所有内容移动到目标目录；
2. 把 backend/.env 里的 TESLA_DATA_DIR 改成目标目录；
3. 打印后续操作提示（重启应用即可）。

安全：目标目录必须为空或不存在；不会删除源目录里未搬走的文件。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from app.core.config import get_settings

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def _write_env(target: Path) -> None:
    lines: list[str] = []
    if _ENV_PATH.is_file():
        lines = _ENV_PATH.read_text(encoding="utf-8").splitlines()

    value = f"TESLA_DATA_DIR={target.as_posix()}"
    replaced = False
    for index, line in enumerate(lines):
        if line.strip().startswith("TESLA_DATA_DIR="):
            lines[index] = value
            replaced = True
            break
    if not replaced:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(
            [
                "# 数据根目录（项目外磁盘），行情/日历/复盘都在这里",
                value,
            ]
        )
    _ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="把数据目录迁移到项目之外")
    parser.add_argument("target", help="目标目录，例如 E:/tesla_data")
    args = parser.parse_args()

    settings = get_settings()
    source = settings.data_dir
    target = Path(args.target).expanduser().resolve()

    if not source.is_dir():
        print(f"[ERROR] 当前数据目录不存在：{source}")
        return 1
    if target == source:
        print("[ERROR] 目标目录与当前数据目录相同")
        return 1
    if target.is_dir() and any(target.iterdir()):
        print(f"[ERROR] 目标目录非空，请换一个空目录：{target}")
        return 1

    target.mkdir(parents=True, exist_ok=True)
    moved = 0
    for item in source.iterdir():
        destination = target / item.name
        if destination.exists():
            print(f"[ERROR] 目标已存在同名文件：{destination}")
            return 1
        shutil.move(str(item), str(destination))
        moved += 1
        print(f"  移动 {item.name} -> {destination}")

    try:
        source.rmdir()
        print(f"  已移除空目录 {source}")
    except OSError:
        print(f"[WARN] 源目录仍非空，未删除：{source}")

    _write_env(target)
    print()
    print(f"完成：{moved} 项已迁移到 {target}")
    print(f"配置已写入 {_ENV_PATH}（TESLA_DATA_DIR={target.as_posix()}）")
    print("重新打开 启动主程序.bat 即可使用新位置的数据。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
