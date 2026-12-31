"""仅在临时目录内模拟通达信，验证从指定板块移除一只股票的边界。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.providers.tdx_sectors import SectorUnavailable, TdxSectorProvider
from app.schemas.sector import SectorOrder
from app.services.sector_service import SectorService


BOARD = "HG-0829"
TARGET = "603225.SH"


class FakeClient:
    def __init__(self, folder):
        self.folder = folder
        self.catalog = [{"Code": BOARD, "Name": "甲"}, {"Code": "B", "Name": "甲"}]
        self.members = {
            "ZXG": [TARGET],
            BOARD: ["000001.SZ", TARGET, "600888.SH"],
            "B": [TARGET, "000002.SZ"],
        }
        self.reads = []
        self.del_user_block = Mock(side_effect=self.delete)

    def get_user_sector(self):
        return self.catalog

    def get_stock_list_in_sector(self, code, block_type, list_type):
        self.reads.append((code, block_type, list_type))
        return [{"Code": symbol, "Name": symbol} for symbol in self.members[code]]

    def delete(self, *, block_code, stock_list, show, block_bond):
        self.members[block_code].remove(stock_list[0])
        path = self.folder / (block_code + ".blk")
        if path.is_file() and stock_list == [TARGET]:
            path.write_bytes(path.read_bytes().replace(b"1603225\r\n", b""))
        return {"ErrorId": "0"}


class SectorRemovalTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "tdx"
        self.settings = Settings(_env_file=None, tdx_dir=root, data_dir=Path(tmp.name) / "data")
        self.folder = root / "T0002" / "blocknew"
        self.folder.mkdir(parents=True)
        self.tq = FakeClient(self.folder)
        self.enterContext(patch("app.services.sector_service.IndependentProvider",
                                lambda root, **_: TdxSectorProvider(root)))
        self.service = SectorService(self.settings)
        self.service._provider._client = self.tq
        self.enterContext(patch("app.providers.tdx_sectors.sleep"))

    def check_rejected(self, code=BOARD, symbol=TARGET, error=ValueError):
        before = self.service.cached()
        with self.assertRaises(error):
            self.service.remove_stock(code, symbol)
        self.tq.del_user_block.assert_not_called()
        self.assertEqual(self.service.cached(), before)
        self.assertEqual(SectorService(self.settings).cached(), before)
        self.service._provider._client = self.tq

    def test_only_selected_board_changes_and_locked_order_survives_restart(self):
        self.service.refresh()
        before = self.service.reorder(SectorOrder(codes=["ZXG", "B", BOARD], pinned=["ZXG", "B"], locked=True))
        self.tq.reads.clear()
        result = self.service.remove_stock(BOARD, TARGET, block_name="甲")
        self.tq.del_user_block.assert_called_once_with(
            block_code=BOARD, stock_list=[TARGET], show=False, block_bond=0,
        )
        self.assertGreaterEqual(self.tq.reads.count((BOARD, 1, 1)), 2)
        self.assertEqual(result.sectors[:2], before.sectors[:2])
        self.assertEqual([s.code for s in result.sectors], ["ZXG", "B", BOARD])
        self.assertEqual([m.symbol for m in result.sectors[2].members], ["000001.SZ", "600888.SH"])
        self.assertTrue(result.locked)
        self.assertEqual(result.pinned_count, 2)
        self.assertEqual(self.service.cached(), result)
        self.assertEqual(SectorService(self.settings).cached(), result)
        with self.assertRaises(ValueError):
            self.service.remove_stock(BOARD, TARGET)
        self.tq.del_user_block.assert_called_once()

    def test_last_watchlist_member_leaves_empty_pinned_watchlist(self):
        (self.folder / "ZXG.blk").write_bytes(b"1603225\r\n")
        before = self.service.refresh()
        result = self.service.remove_stock("ZXG", TARGET)
        self.tq.del_user_block.assert_called_once_with(
            block_code="ZXG", stock_list=[TARGET], show=False, block_bond=0,
        )
        self.assertEqual((result.sectors[0].code, result.sectors[0].name), ("ZXG", "自选股"))
        self.assertEqual(result.sectors[0].members, [])
        self.assertEqual(result.pinned_count, 1)
        self.assertEqual(result.sectors[1:], before.sectors[1:])
        self.assertEqual(SectorService(self.settings).cached(), result)

    def test_last_member_requires_local_file_before_write(self):
        self.service.refresh()
        self.check_rejected("ZXG", error=SectorUnavailable)

    def test_already_empty_file_cannot_confirm_removal_of_last_member(self):
        self.service.refresh()
        (self.folder / "ZXG.blk").write_bytes(b"")
        self.check_rejected("ZXG", error=SectorUnavailable)

    def test_empty_readback_with_unchanged_file_cannot_confirm_last_removal(self):
        (self.folder / "ZXG.blk").write_bytes(b"1603225\r\n")
        before = self.service.refresh()
        self.tq.del_user_block.side_effect = lambda **kwargs: self.tq.members["ZXG"].clear()
        with self.assertRaises(SectorUnavailable):
            self.service.remove_stock("ZXG", TARGET)
        self.tq.del_user_block.assert_called_once()
        self.assertEqual(self.service.cached(), before)
        self.assertEqual(SectorService(self.settings).cached(), before)

    def test_unconfirmed_empty_catalog_blocks_watchlist_write_too(self):
        self.tq.members["ZXG"].append("000001.SZ")
        self.service.refresh()
        (self.folder / "blocknew.cfg").write_bytes(b"nonempty")
        self.tq.catalog.clear()
        self.check_rejected("ZXG", error=SectorUnavailable)

    def test_client_failure_during_preflight_never_writes(self):
        self.service.refresh()
        with patch.object(self.tq, "get_stock_list_in_sector", side_effect=SystemExit(20)):
            self.check_rejected(error=SectorUnavailable)

    def test_no_snapshot_unknown_board_or_stock_from_another_board_never_writes(self):
        self.check_rejected()
        self.service.refresh()
        self.check_rejected("UNKNOWN")
        self.check_rejected(symbol="000002.SZ")

    def test_stale_block_name_from_page_is_rejected_before_client_access(self):
        before = self.service.refresh()
        with patch.object(self.tq, "get_user_sector") as catalog, self.assertRaises(ValueError):
            self.service.remove_stock(BOARD, TARGET, block_name="已过期的板块名")
        catalog.assert_not_called()
        self.tq.del_user_block.assert_not_called()
        self.assertEqual(self.service.cached(), before)

    def test_stale_or_ambiguous_catalog_never_writes(self):
        self.service.refresh()
        first, second = self.tq.catalog
        for catalog in ([second], [dict(first, Name="改名"), second], [first, dict(first, Code=BOARD.lower())]):
            with self.subTest(catalog=catalog):
                self.tq.catalog = catalog
                self.check_rejected()

    def test_changed_member_order_missing_stock_or_duplicate_never_writes(self):
        self.service.refresh()
        a, b, c = self.tq.members[BOARD]
        for members in ([c, b, a], [a, c], [a, b, b, c], [a, b, c, c]):
            with self.subTest(members=members):
                self.tq.members[BOARD] = members
                self.check_rejected()

    def test_duplicate_already_in_snapshot_never_writes(self):
        self.tq.members[BOARD].append("600888.SH")
        self.service.refresh()
        self.check_rejected()

    def test_only_tq_confirmed_cross_market_members_can_be_removed(self):
        self.tq.members[BOARD].extend(["ABC.US", "NK0Y.OT"])
        self.service.refresh()
        self.check_rejected(symbol="NK0Y.OT")
        result = self.service.remove_stock(BOARD, "ABC.US")
        self.tq.del_user_block.assert_called_once_with(
            block_code=BOARD, stock_list=["ABC.US"], show=False, block_bond=0,
        )
        self.assertEqual([m.symbol for m in result.sectors[1].members], self.tq.members[BOARD])

    def test_file_only_member_is_protected_and_keeps_its_position(self):
        path = self.folder / (BOARD + ".blk")
        path.write_bytes(b"0000001\r\n74#ABC\r\n1603225\r\n12#XYZ\r\n1600888\r\n")
        self.service.refresh()
        self.check_rejected(symbol="ABC.US")
        self.check_rejected(symbol="12#XYZ")
        result = self.service.remove_stock(BOARD, TARGET)
        self.assertEqual(
            [m.symbol for m in result.sectors[1].members], ["000001.SZ", "ABC.US", "12#XYZ", "600888.SH"],
        )

    def test_acknowledgment_without_change_preserves_snapshot(self):
        before = self.service.refresh()
        self.tq.del_user_block.side_effect = None
        for status in ("0", "1"):
            with self.subTest(status=status):
                self.service._provider._client = self.tq
                self.tq.reads.clear()
                self.tq.del_user_block.reset_mock()
                self.tq.del_user_block.return_value = {"ErrorId": status}
                with self.assertRaises(SectorUnavailable):
                    self.service.remove_stock(BOARD, TARGET)
                self.tq.del_user_block.assert_called_once()
                self.assertGreaterEqual(self.tq.reads.count((BOARD, 1, 1)), 2)
                self.assertEqual(self.service.cached(), before)
                self.assertEqual(SectorService(self.settings).cached(), before)

    def test_exception_after_write_accepts_verified_result_without_retry(self):
        def lost_response(**kwargs):
            self.tq.delete(**kwargs)
            raise TimeoutError()

        self.service.refresh()
        self.tq.del_user_block.side_effect = lost_response
        result = self.service.remove_stock(BOARD, TARGET)
        self.tq.del_user_block.assert_called_once()
        self.assertEqual([m.symbol for m in result.sectors[1].members], ["000001.SZ", "600888.SH"])
        self.assertEqual(SectorService(self.settings).cached(), result)

    def test_local_save_failure_keeps_verified_change_in_memory_without_retry(self):
        before = self.service.refresh()
        with patch("app.services.sector_service._save", side_effect=PermissionError()):
            result = self.service.remove_stock(BOARD, TARGET)
        self.assertFalse(result.saved)
        self.assertEqual(self.service.cached(), result)
        self.assertEqual([m.symbol for m in result.sectors[1].members], ["000001.SZ", "600888.SH"])
        self.assertEqual(SectorService(self.settings).cached(), before)
        with self.assertRaises(ValueError):
            self.service.remove_stock(BOARD, TARGET)
        self.tq.del_user_block.assert_called_once()

    def test_unexpected_second_change_after_write_is_not_published(self):
        def changed_elsewhere(**kwargs):
            self.tq.delete(**kwargs)
            self.tq.members[BOARD].reverse()
            return {"ErrorId": "0"}

        before = self.service.refresh()
        self.tq.del_user_block.side_effect = changed_elsewhere
        with self.assertRaises(SectorUnavailable):
            self.service.remove_stock(BOARD, TARGET)
        self.tq.del_user_block.assert_called_once()
        self.assertEqual(self.service.cached(), before)
        self.assertEqual(SectorService(self.settings).cached(), before)
