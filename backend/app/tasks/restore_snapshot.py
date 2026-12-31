"""校验仓库中的行情快照，按需还原到一个空目录。"""

import argparse
import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path

from app.db import MarketStore


SNAPSHOT = Path(__file__).resolve().parents[3] / "data" / "snapshot-20261231"
MEMBER = re.compile(
    r"market/by_symbol/[0-9]{6}\.(?:SH|SZ|BJ)/(1d|1w|1mo|1m|5m|30m|ticks)/[0-9-]+\.parquet"
)


def verify(folder: Path) -> dict:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = (folder / entry["path"]).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            raise ValueError(f"快照文件缺失或路径无效 {path}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != entry["sha256"]:
            raise ValueError(f"校验失败 {path.name}")
    return manifest


def unpack(path: Path, target: Path, *, by_date: bool) -> int:
    if by_date:
        import pyarrow.parquet as pq

        from app.db.datasets import DATASET_DIRS, DATASETS
        from app.db.lake import _write_date_tree

        specs = {period: DATASETS[key] for key, period in DATASET_DIRS.items()}
    count = 0
    with tarfile.open(path, "r|xz", bufsize=128 * 1024) as archive:
        for member in archive:
            match = MEMBER.fullmatch(member.name)
            if not match or not member.isfile() or member.issparse():
                raise ValueError(f"无效行情文件 {member.name}")
            output = target / member.name
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, output.open("xb") as dest:
                shutil.copyfileobj(source, dest)
            if by_date:
                spec = specs[match[1]]
                table = pq.read_table(output).select(spec.columns).cast(spec.schema)
                _write_date_tree(target / "market", spec, table, "replace")
            count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, help="空目录。省略时仅校验")
    parser.add_argument("--by-date", action="store_true", help="同时重建占用大量磁盘空间的按日副本")
    args = parser.parse_args()
    if args.by_date and not args.target:
        parser.error("--by-date 需要指定目标目录")
    manifest = verify(SNAPSHOT)
    print(f"已校验 {len(manifest['files'])} 个文件")
    if not args.target:
        return
    target = args.target.expanduser().resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        parser.error("请指定空目录，已有数据不会被覆盖")
    target.mkdir(parents=True, exist_ok=True)
    for entry in manifest["files"]:
        path = SNAPSHOT / entry["path"]
        if path.name.endswith(".tar.xz"):
            print(f"还原 {path.name}", flush=True)
            if unpack(path, target, by_date=args.by_date) != entry["files"]:
                raise ValueError(f"文件数量不符 {path.name}")
        else:
            dest = target / entry["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as source, dest.open("xb") as output:
                shutil.copyfileobj(source, output)
    # 目录库的视图指向绝对路径，换机器后需按实际位置重新绑定。
    MarketStore(target).initialize()
    print(f"还原完成 {target}")


if __name__ == "__main__":
    main()
