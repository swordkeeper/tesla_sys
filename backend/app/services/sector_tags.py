"""实时板块本机标签，以含市场后缀的股票代码跨板块共享。"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


class SectorTags:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # 每次请求单独连接。连接的上下文负责事务，closing 负责释放文件句柄。
        with closing(sqlite3.connect(self._path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS sector_tags ("
                "symbol TEXT NOT NULL PRIMARY KEY, tag TEXT NOT NULL)"
            )
            yield db

    def all(self) -> dict[str, str]:
        with self._connect() as db:
            return dict(db.execute("SELECT symbol, tag FROM sector_tags"))

    def set(self, symbol: str, tag: str) -> dict[str, str]:
        if not isinstance(symbol, str) or not 1 <= len(symbol.strip()) <= 64 or not symbol.isprintable():
            raise ValueError("股票代码无效。")
        if not isinstance(tag, str):
            raise ValueError("标签必须是文本。")
        symbol, tag = symbol.strip(), tag.strip()
        if len(tag) > 32 or any(ord(c) < 32 for c in tag):
            raise ValueError("标签须为最多 32 个字符的单行文本。")

        with self._connect() as db:
            if tag:
                db.execute(
                    "INSERT INTO sector_tags(symbol, tag) VALUES (?, ?) "
                    "ON CONFLICT(symbol) DO UPDATE SET tag = excluded.tag",
                    (symbol, tag),
                )
            else:
                db.execute("DELETE FROM sector_tags WHERE symbol = ?", (symbol,))
            return dict(db.execute("SELECT symbol, tag FROM sector_tags"))
