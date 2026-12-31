"""只使用临时目录验证本机标签库。"""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from app.services.sector_tags import SectorTags


class SectorTagsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "data" / "sector_tags.sqlite3"
        self.tags = SectorTags(self.path)

    def test_lazy_storage_and_shared_tags_across_views(self):
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(self.tags.all(), {})
        self.assertEqual(self.tags.set("000001.SZ", "  观察  "), {"000001.SZ": "观察"})
        other = SectorTags(self.path)
        self.assertEqual(other.all(), {"000001.SZ": "观察"})
        self.assertEqual(other.set("000001.SZ", "重点"), {"000001.SZ": "重点"})
        self.assertEqual(self.tags.all(), {"000001.SZ": "重点"})

    def test_full_symbol_and_selective_clear(self):
        expected = {"000001.SZ": "深圳", "000001.SH": "上海", "00700.HK": "港股", "AAPL.US": "美股"}
        for symbol, tag in expected.items():
            self.tags.set(symbol, tag)
        self.assertEqual(self.tags.all(), expected)
        del expected["000001.SH"]
        self.assertEqual(self.tags.set("000001.SH", " \t "), expected)
        self.assertEqual(self.tags.set("000001.SH", ""), expected)
        self.assertEqual(SectorTags(self.path).all(), expected)

    def test_validation_before_write(self):
        symbol = "600000.SH"
        tag = "股" * 32
        self.assertEqual(self.tags.set(symbol, f" {tag} "), {symbol: tag})
        for key, value in (
            ("", "标签"), ("  ", "标签"), (None, "标签"), ("a" * 65, "标签"),
            (symbol, None), (symbol, tag + "股"), (symbol, "换\n行"), (symbol, "a\x00b"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.tags.set(key, value)
        self.assertEqual(self.tags.all(), {symbol: tag})

    def test_literal_text(self):
        tag = "'); DROP TABLE sector_tags; --"
        self.tags.set("000001.SZ", tag)
        self.assertEqual(self.tags.all(), {"000001.SZ": tag})

    def test_concurrent_first_writes_return_consistent_snapshots(self):
        expected = {f"{i:06}.SZ": f"观察{i}" for i in range(1, 25)}
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(self.tags.set, expected, expected.values()))
        for symbol, snapshot in zip(expected, results):
            self.assertEqual(snapshot[symbol], expected[symbol])
        self.assertEqual(sorted(map(len, results)), list(range(1, len(expected) + 1)))
        self.assertEqual(self.tags.all(), expected)

    def test_corrupt_file_is_not_replaced(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"invalid sqlite file")
        with self.assertRaises(sqlite3.Error):
            self.tags.all()
        self.assertEqual(self.path.read_bytes(), b"invalid sqlite file")
