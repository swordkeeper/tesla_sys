"""临时文件模拟本机通达信目录，全程禁止加载客户端。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.providers.tdx_board_files import read_local_sectors
from app.providers.tdx_sectors import SectorUnavailable
from app.schemas.sector import Sector, SectorMember


def _board(code, name):
    return name.encode("gb18030").ljust(50, b"\0") + code.encode("gb18030").ljust(70, b"\0")


def _record(code, name):
    return (code.encode().ljust(31, b"\0") + name.encode("gb18030")).ljust(360, b"\0")


class LocalBoardFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "T0002" / "blocknew"
        self.folder.mkdir(parents=True)
        self.cfg = self.folder / "blocknew.cfg"
        self.cfg.write_bytes(_board("A-1", "测试板"))
        (self.folder / "ZXG.blk").write_bytes(b"")
        (self.folder / "A-1.blk").write_bytes(b"1600001\r\n0000002\r\n2920003\r\n")
        loader = self.enterContext(patch("app.providers.tdx_sectors._load_client", side_effect=AssertionError()))
        self.addCleanup(loader.assert_not_called)

    def test_catalog_and_members_keep_file_order_without_orphans_or_duplicate_watchlist(self):
        self.cfg.write_bytes(_board("B", "空板") + _board("ZXG", "旧名") + _board("A-1", "新名称"))
        (self.folder / "B.blk").write_bytes(b"\r\n")
        (self.folder / "ORPHAN.blk").write_bytes(b"invalid")
        rows = read_local_sectors(self.root, [])
        self.assertEqual([(s.code, s.name) for s in rows], [("ZXG", "自选股"), ("B", "空板"), ("A-1", "新名称")])
        self.assertEqual(rows[0].members, [])
        self.assertEqual(rows[1].members, [])
        self.assertEqual([m.symbol for m in rows[2].members], ["600001.SH", "000002.SZ", "920003.BJ"])

    def test_cross_market_preserves_unknown_identifiers_and_uses_previous_names(self):
        (self.folder / "ZXG.blk").write_bytes(b"74#ABC\r\n12#XYZ\r\n31#00700\r\n27#HSI\r\n99#OTHER\r\n")
        previous = [Sector(code="B", name="旧目录", members=[
            SectorMember(symbol="XYZ.OT", name="合约"), SectorMember(symbol="ABC.US", name="美国股票"),
        ])]
        rows = read_local_sectors(self.root, previous)
        self.assertEqual([(m.symbol, m.name) for m in rows[0].members], [
            ("ABC.US", "美国股票"), ("XYZ.OT", "合约"), ("00700.HK", ""), ("HSI.HI", ""), ("99#OTHER", ""),
        ])
        self.assertEqual(read_local_sectors(self.root, [])[0].members[1].symbol, "12#XYZ")

    def test_new_symbols_use_matching_market_name_cache_only(self):
        cache = self.folder.parent / "hq_cache"
        cache.mkdir()
        (cache / "shs.tnf").write_bytes(bytes(50) + _record("600001", "另一名称"))
        (cache / "szs.tnf").write_bytes(bytes(50) + _record("000001", "无关") + _record("000002", "深圳"))
        (cache / "bjs.tnf").write_bytes(bytes(50) + _record("920003", "北京"))
        (cache / "tdxmgag.cfg").write_text("ABC|美股|其他字段", encoding="gb18030")
        (self.folder / "ZXG.blk").write_bytes(b"74#ABC\r\n")
        old = [Sector(code="ZXG", name="自选股", members=[SectorMember(symbol="600001.SH", name="上海")])]
        rows = read_local_sectors(self.root, old)
        self.assertEqual([m.name for board in rows for m in board.members], ["美股", "上海", "深圳", "北京"])
        (cache / "shs.tnf").write_bytes(b"unknown format")
        self.assertEqual(read_local_sectors(self.root, [])[1].members[0].name, "")

    def test_empty_catalog_retains_watchlist(self):
        self.cfg.write_bytes(b"")
        (self.folder / "ZXG.blk").write_bytes(b"1600001\r\n")
        rows = read_local_sectors(self.root, [])
        self.assertEqual([s.code for s in rows], ["ZXG"])
        self.assertEqual(rows[0].members[0].symbol, "600001.SH")

    def test_corrupt_duplicate_and_unsafe_catalog_fail_without_mutating_previous(self):
        old = read_local_sectors(self.root, [])
        for raw in (b"truncated", bytes(120), _board("../A", "非法路径"),
                    _board("A-1", "甲") + _board("a-1", "乙"), _board("MISSING", "缺文件")):
            with self.subTest(raw=raw):
                self.cfg.write_bytes(raw)
                with self.assertRaises(SectorUnavailable):
                    read_local_sectors(self.root, old)
                self.assertEqual(len(old[1].members), 3)

    def test_incomplete_member_fails_entire_read(self):
        (self.folder / "A-1.blk").write_bytes(b"1600001\r\n00000")
        with self.assertRaises(SectorUnavailable):
            read_local_sectors(self.root, [])

    def test_catalog_changed_during_read_raises(self):
        with patch.object(Path, "read_bytes", side_effect=[_board("A-1", "旧"), _board("A-1", "新")]):
            with self.assertRaises(SectorUnavailable):
                read_local_sectors(self.root, [])
