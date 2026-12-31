"""在临时目录中验证自定义板块快照和涨跌幅，不访问真实的通达信客户端。"""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pandas as pd

from app.core.config import Settings
from app.providers.tdx_sectors import SectorUnavailable, TdxSectorProvider
from app.schemas.sector import SectorOrder
from app.services.sector_service import SectorService


class SectorSyncTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "tdx"
        self.settings = Settings(_env_file=None, tdx_dir=root, data_dir=Path(tmp.name) / "data")
        self.folder = root / "T0002" / "blocknew"
        self.folder.mkdir(parents=True)
        (self.folder / "A.blk").write_bytes(b"1000001\r\n")
        (self.folder / "ZXG.blk").write_bytes(b"1600888\r\n")
        self.tq = Mock()
        self.catalog = [{"Code": "A", "Name": "甲"}]
        self.members = {
            "ZXG": [{"Code": "600888.SH", "Name": "自选测试"}],
            "A": [{"Code": "000001.SH", "Name": "测试"}],
        }
        self.tq.get_user_sector.return_value = self.catalog
        self.tq.get_stock_list_in_sector.side_effect = self.read_members
        loader = patch("app.providers.tdx_sectors._load_client", return_value=self.tq)
        self.load_client = loader.start()
        self.addCleanup(loader.stop)
        self.enterContext(patch("app.services.sector_service.IndependentProvider",
                                lambda root, **_: TdxSectorProvider(root)))
        self.service = SectorService(self.settings)

    def read_members(self, code, block_type, list_type):
        self.assertEqual((block_type, list_type), (1, 1))
        return self.members[code]

    def test_watchlist_and_custom_sectors_append_new_sectors(self):
        first = self.service.refresh()
        self.assertEqual([r.code for r in first.sectors], ["ZXG", "A"])
        self.assertEqual(first.pinned_count, 1)
        self.assertEqual([m.symbol for m in first.sectors[0].members], ["600888.SH"])
        self.catalog.insert(0, {"Code": "B-1", "Name": "乙"})
        self.members["B-1"] = []
        self.catalog[1]["Name"] = "改名"
        rows = self.service.refresh().sectors
        self.assertEqual([r.name for r in rows], ["自选股", "改名", "乙"])
        self.assertEqual(rows[2].members, [])
        self.assertEqual(SectorService(self.settings).cached().sectors, rows)
        self.catalog.pop()
        self.assertEqual([r.code for r in self.service.refresh().sectors], ["ZXG", "B-1"])
        self.tq.get_sector_list.assert_not_called()

    def test_catalog_watchlist_is_read_once_and_cannot_be_moved_or_unpinned(self):
        self.catalog.append({"Code": "ZXG", "Name": "旧名称"})
        first = self.service.refresh()
        self.assertEqual([(s.code, s.name) for s in first.sectors], [("ZXG", "自选股"), ("A", "甲")])
        self.assertEqual(first.pinned_count, 1)
        calls = self.tq.get_stock_list_in_sector.call_args_list
        self.assertCountEqual([call.args[0] for call in calls], ["ZXG", "A"])
        for order in (
            SectorOrder(codes=["A", "ZXG"], pinned=["A", "ZXG"]),
            SectorOrder(codes=["ZXG", "A"], pinned=[]),
            SectorOrder(codes=["A"], pinned=["A"]),
        ):
            with self.subTest(order=order), self.assertRaises(ValueError):
                self.service.reorder(order)
        self.assertEqual(self.service.cached(), first)
        self.assertEqual(SectorService(self.settings).cached(), first)

    def test_empty_watchlist_requires_empty_file_and_preserves_previous_on_error(self):
        first = self.service.refresh()
        self.members["ZXG"].clear()
        with self.assertRaises(SectorUnavailable):
            self.service.refresh()
        self.assertEqual(self.service.cached(), first)
        self.assertEqual(SectorService(self.settings).cached(), first)
        (self.folder / "ZXG.blk").write_bytes(b"")
        empty = self.service.refresh()
        self.assertEqual([s.code for s in empty.sectors], ["ZXG", "A"])
        self.assertEqual(empty.sectors[0].members, [])
        self.assertEqual(empty.pinned_count, 1)
        self.assertEqual(SectorService(self.settings).cached(), empty)

    def test_legacy_snapshot_and_locked_order_add_watchlist_before_existing_pins(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        current = self.service.refresh()
        old = current.model_copy(update={"sectors": current.sectors[1:]})
        (self.settings.data_dir / "tdx_sectors.json").write_text(old.model_dump_json(), encoding="utf-8")
        (self.settings.data_dir / "tdx_sector_order.json").write_text(
            '{"codes":["B","A"],"pinned":["B"],"locked":true}', encoding="utf-8",
        )
        restarted = SectorService(self.settings)
        legacy = restarted.cached()
        self.assertEqual([s.code for s in legacy.sectors], ["ZXG", "B", "A"])
        self.assertEqual(legacy.sectors[0].members, [])
        self.assertEqual(legacy.pinned_count, 2)
        self.assertTrue(legacy.locked)
        self.assertEqual(legacy.updated_at, current.updated_at)
        self.tq.get_user_sector.assert_called_once()
        refreshed = restarted.refresh()
        self.assertEqual([s.code for s in refreshed.sectors], ["ZXG", "B", "A"])
        self.assertEqual(refreshed.sectors[0].members, current.sectors[0].members)
        self.assertEqual(refreshed.pinned_count, 2)
        self.assertTrue(refreshed.locked)
        self.assertEqual(SectorService(self.settings).cached(), refreshed)

    def test_local_order_survives_restart_reorder_rename_delete_and_add(self):
        self.catalog.extend([{"Code": "B", "Name": "乙"}, {"Code": "C", "Name": "丙"}])
        self.members.update(B=[], C=[], D=[], E=[])
        original = self.service.refresh()
        before = (self.settings.data_dir / "tdx_sectors.json").read_bytes()
        changed = self.service.reorder(SectorOrder(codes=["ZXG", "C", "A", "B"], pinned=["ZXG"]))
        self.assertEqual(changed.updated_at, original.updated_at)
        self.assertEqual((self.settings.data_dir / "tdx_sectors.json").read_bytes(), before)
        self.tq.get_user_sector.assert_called_once()
        restarted = SectorService(self.settings)
        self.assertEqual([s.code for s in restarted.cached().sectors], ["ZXG", "C", "A", "B"])
        self.catalog.reverse()
        self.assertEqual([s.code for s in restarted.refresh().sectors], ["ZXG", "C", "A", "B"])
        self.catalog[:] = [
            {"Code": "E", "Name": "戊"}, {"Code": "B", "Name": "乙改名"},
            {"Code": "D", "Name": "丁"}, {"Code": "C", "Name": "丙"},
        ]
        merged = restarted.refresh()
        self.assertEqual([s.name for s in merged.sectors], ["自选股", "丙", "乙改名", "戊", "丁"])
        self.assertEqual(SectorService(self.settings).cached(), merged)
        # 删除后再次加入的代码视为新板块，不能复活原先的位置。
        self.catalog.insert(0, {"Code": "A", "Name": "甲"})
        self.assertEqual([s.code for s in restarted.refresh().sectors], ["ZXG", "C", "B", "E", "D", "A"])

    def test_reject_stale_or_duplicate_order_and_keep_previous_on_write_failure(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        first = self.service.refresh()
        for codes in (["A"], ["A", "A"], ["B", "X"]):
            with self.assertRaises(ValueError):
                self.service.reorder(SectorOrder(codes=["ZXG", *codes], pinned=["ZXG"]))
        with patch("app.services.sector_service._save", side_effect=PermissionError()):
            with self.assertRaises(OSError):
                self.service.reorder(SectorOrder(codes=["ZXG", "B", "A"], pinned=["ZXG"]))
        self.assertEqual(self.service.cached(), first)
        self.assertEqual(SectorService(self.settings).cached(), first)

    def test_legacy_order_multiple_pins_and_lock_survive_restart(self):
        self.catalog.extend([{"Code": "B", "Name": "乙"}, {"Code": "C", "Name": "丙"}])
        self.members.update(B=[], C=[])
        self.service.refresh()
        content = self.settings.data_dir / "tdx_sectors.json"
        before = content.read_bytes()
        order_file = self.settings.data_dir / "tdx_sector_order.json"
        order_file.write_text('{"codes":["B","A","C"]}', encoding="utf-8")
        service = SectorService(self.settings)
        legacy = service.cached()
        self.assertEqual([s.code for s in legacy.sectors], ["ZXG", "B", "A", "C"])
        self.assertEqual(legacy.pinned_count, 1)
        self.assertFalse(legacy.locked)
        order = SectorOrder(codes=["ZXG", "C", "B", "A"], pinned=["ZXG", "C", "B"], locked=True)
        locked = service.reorder(order)
        self.assertEqual(locked.pinned_count, 3)
        self.assertTrue(locked.locked)
        self.assertEqual(locked.updated_at, legacy.updated_at)
        self.assertEqual(SectorOrder.model_validate_json(order_file.read_bytes()), order)
        self.assertEqual(SectorService(self.settings).cached(), locked)
        self.assertEqual(content.read_bytes(), before)
        self.tq.get_user_sector.assert_called_once()

    def test_locked_order_allows_only_explicit_unlock_with_same_pins(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        self.service.refresh()
        locked = self.service.reorder(SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A"], locked=True))
        for order in (
            SectorOrder(codes=["ZXG", "B", "A"], pinned=["ZXG", "B"], locked=True),
            SectorOrder(codes=["ZXG", "B", "A"], pinned=["ZXG", "B"], locked=False),
            SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A", "B"], locked=False),
            SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG"], locked=False),
            SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A"]),
        ):
            with self.subTest(order=order), self.assertRaises(ValueError):
                self.service.reorder(order)
        self.assertEqual(self.service.cached(), locked)
        self.assertEqual(SectorService(self.settings).cached(), locked)
        unlocked = self.service.reorder(SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A"], locked=False))
        self.assertFalse(unlocked.locked)
        self.assertEqual(unlocked.pinned_count, 2)
        changed = self.service.reorder(SectorOrder(codes=["ZXG", "B", "A"], pinned=["ZXG"], locked=False))
        self.assertEqual(changed.pinned_count, 1)
        self.assertEqual(SectorService(self.settings).cached(), changed)

    def test_locked_catalog_sync_removes_deleted_pins_and_appends_new_sectors(self):
        self.catalog.extend([{"Code": "B", "Name": "乙"}, {"Code": "C", "Name": "丙"}])
        self.members.update(B=[], C=[], D=[])
        self.service.refresh()
        self.service.reorder(SectorOrder(codes=["ZXG", "B", "C", "A"], pinned=["ZXG", "B", "C"], locked=True))
        self.catalog[:] = [
            {"Code": "D", "Name": "丁"}, {"Code": "A", "Name": "甲"},
            {"Code": "C", "Name": "丙改名"},
        ]
        merged = self.service.refresh()
        self.assertEqual([s.name for s in merged.sectors], ["自选股", "丙改名", "甲", "丁"])
        self.assertEqual(merged.pinned_count, 2)
        self.assertTrue(merged.locked)
        self.catalog.insert(0, {"Code": "B", "Name": "乙"})
        restored = SectorService(self.settings).refresh()
        self.assertEqual([s.code for s in restored.sectors], ["ZXG", "C", "A", "D", "B"])
        self.assertEqual(restored.pinned_count, 2)
        self.assertTrue(restored.locked)

    def test_reject_nonprefix_pins_and_keep_lock_on_save_failure(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        self.service.refresh()
        for pinned in (["B"], ["B", "A"], ["A", "A"], ["A", "X"]):
            with self.subTest(pinned=pinned), self.assertRaises(ValueError):
                self.service.reorder(SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", *pinned]))
        locked = self.service.reorder(SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A"], locked=True))
        with patch("app.services.sector_service._save", side_effect=PermissionError()):
            with self.assertRaises(OSError):
                self.service.reorder(SectorOrder(codes=["ZXG", "A", "B"], pinned=["ZXG", "A"], locked=False))
        self.assertEqual(self.service.cached(), locked)
        self.assertEqual(SectorService(self.settings).cached(), locked)

    def test_cached_does_not_read_tdx_until_refresh(self):
        self.assertIsNone(self.service.cached())
        self.load_client.assert_not_called()
        first = self.service.refresh()
        self.assertTrue(first.saved)
        self.assertIsNotNone(first.updated_at.utcoffset())
        self.members["A"].append({"Code": "000002.SZ"})
        self.assertEqual(self.service.cached(), first)
        self.assertEqual(len(self.service.cached().sectors[1].members), 1)
        self.tq.get_user_sector.assert_called_once()
        self.assertEqual(self.tq.get_stock_list_in_sector.call_count, 2)
        # 即便本地成员文件没变，主动刷新仍要读取通达信的最新内容。
        self.assertEqual(len(self.service.refresh().sectors[1].members), 2)
        self.assertEqual(self.tq.get_stock_list_in_sector.call_count, 4)

    def test_automatic_refresh_is_shared_but_manual_refresh_always_reads(self):
        with patch("app.services.sector_service.monotonic", return_value=100) as clock:
            first = self.service.refresh()
            self.members["ZXG"][0]["Name"] = "用户改名"
            self.assertEqual(self.service.refresh(automatic=True), first)
            self.tq.get_user_sector.assert_called_once()
            manual = self.service.refresh()
            self.assertEqual(manual.sectors[0].members[0].name, "用户改名")
            self.assertEqual(self.tq.get_user_sector.call_count, 2)
            clock.return_value += 31
            self.members["ZXG"][0]["Name"] = "到期更新"
            updated = self.service.refresh(automatic=True)
            self.assertEqual(updated.sectors[0].members[0].name, "到期更新")
            self.assertEqual(self.tq.get_user_sector.call_count, 3)

    def test_cross_market_and_empty_members(self):
        self.members["A"].append({"Code": "000002.SZ"})
        self.members["A"].reverse()
        (self.folder / "A.blk").write_bytes(b"0000002\r\n74#ABC\r\n1000001\r\n")
        rows = self.service.refresh().sectors
        self.assertEqual([s.symbol for s in rows[1].members], ["000002.SZ", "ABC.US", "000001.SH"])
        self.members["A"].clear()
        (self.folder / "A.blk").write_bytes(b"")
        self.assertEqual(self.service.refresh().sectors[1].members, [])
        self.assertEqual(SectorService(self.settings).cached().sectors[1].members, [])

    def test_cross_market_ot_is_not_duplicated_by_raw_file(self):
        self.members["A"] = [{"Code": "NK0Y.OT", "Name": "指数"}, {"Code": "ABC.US", "Name": "股票"}]
        (self.folder / "A.blk").write_bytes(b"12#NK0Y\r\n74#ABC\r\n16#UNKNOWN\r\n")
        members = self.service.refresh().sectors[1].members
        self.assertEqual([m.symbol for m in members], ["NK0Y.OT", "ABC.US", "16#UNKNOWN"])
        self.assertEqual(members[0].name, "指数")

    def test_restart_offline_then_reconnect(self):
        first = self.service.refresh()
        self.load_client.reset_mock()
        restarted = SectorService(self.settings)
        restored = restarted.cached()
        self.load_client.assert_not_called()
        self.assertEqual(restored.sectors, first.sectors)
        self.assertEqual(restored.updated_at, first.updated_at)
        self.tq.get_user_sector.side_effect = RuntimeError()
        with self.assertRaises(SectorUnavailable):
            restarted.refresh()
        self.assertEqual(restarted.cached(), first)
        self.assertEqual(SectorService(self.settings).cached(), first)
        self.tq.get_user_sector.side_effect = None
        self.members["A"][0]["Name"] = "新名称"
        updated = restarted.refresh()
        self.assertEqual(updated.sectors[1].members[0].name, "新名称")
        self.assertEqual(SectorService(self.settings).cached(), updated)

    def test_incomplete_read_preserves_previous_snapshot(self):
        first = self.service.refresh()
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.tq.get_stock_list_in_sector.side_effect = [self.members["ZXG"], self.members["A"], RuntimeError()]
        with self.assertRaises(SectorUnavailable):
            self.service.refresh()
        self.assertEqual(self.service.cached(), first)
        self.assertEqual(SectorService(self.settings).cached(), first)

    def test_no_snapshot_when_offline_on_first_use(self):
        # 部分版本的 TQ 在初始化或清理连接时会主动调用 sys.exit。
        self.tq.initialize.side_effect = SystemExit(1)
        self.tq.close.side_effect = SystemExit(1)
        with self.assertRaises(SectorUnavailable):
            self.service.refresh()
        self.assertIsNone(self.service.cached())
        self.assertIsNone(SectorService(self.settings).cached())
        with self.assertRaises(SectorUnavailable):
            TdxSectorProvider(None).read()

    def test_empty_sdk_response_requires_empty_catalog(self):
        first = self.service.refresh()
        self.catalog.clear()
        catalog = self.folder / "blocknew.cfg"
        catalog.write_bytes(b"A")
        with self.assertRaises(SectorUnavailable):
            self.service.refresh()
        self.assertEqual(SectorService(self.settings).cached(), first)
        catalog.write_bytes(b"")
        self.assertEqual(self.service.refresh().sectors, [first.sectors[0]])
        self.assertEqual(SectorService(self.settings).cached().sectors, [first.sectors[0]])

    def test_unwritable_data_directory_keeps_new_data_in_memory(self):
        # 用普通文件阻止创建子目录，在 Windows 和高权限环境下也能稳定模拟写失败。
        blocked = self.settings.data_dir.with_name("blocked")
        blocked.touch()
        service = SectorService(self.settings.model_copy(update={"data_dir": blocked}))
        snapshot = service.refresh()
        self.assertFalse(snapshot.saved)
        self.assertEqual(snapshot.sectors[1].members[0].name, "测试")
        self.assertEqual(service.cached(), snapshot)

    def prepare_quotes(self, symbols, *, hour=10):
        now = datetime(2026, 12, 30, hour, 30, tzinfo=timezone(timedelta(hours=8)))
        clock = patch("app.providers.tdx_quotes.market_now", return_value=now)
        clock.start()
        self.addCleanup(clock.stop)
        self.tq.get_trading_calendar.return_value = ["20261229", "20261230"]
        self.members["A"] = [{"Code": code, "Name": "测试"} for code in symbols]
        return self.service.refresh()

    def test_intraday_quotes_filter_duplicates_and_preserve_snapshot(self):
        symbol = "600001.SH"
        before = self.prepare_quotes([symbol]).model_copy(deep=True)
        self.tq.get_market_snapshot.return_value = {"Now": "11.00", "LastClose": "10.00"}
        result = self.service.quotes([symbol, "000002.SZ", symbol])
        self.assertTrue(result.live)
        self.assertIsNotNone(result.updated_at)
        self.assertEqual(result.quotes, {symbol: 10.0})
        self.assertEqual(result.prices, {symbol: 11.0})
        self.assertEqual(result.previous, {symbol: 10.0})
        self.tq.get_market_snapshot.assert_called_once()
        self.tq.get_user_sector.assert_called_once()
        self.assertEqual(self.tq.get_stock_list_in_sector.call_count, 2)
        self.assertEqual(self.service.cached(), before)
        self.assertEqual(SectorService(self.settings).cached(), before)

    def test_watchlist_only_quotes_follow_membership_changes(self):
        self.prepare_quotes(["600001.SH"])
        self.tq.get_pricevol.return_value = {"600888.SH": {"Now": 10, "LastClose": 10}}
        requested = ["600888.SH", "600888.SH", "000111.SZ"]
        self.assertEqual(self.service.quotes(requested).quotes, {"600888.SH": 0.0})
        self.tq.get_pricevol.assert_called_once_with(stock_list=["600888.SH"])
        self.members["ZXG"].clear()
        (self.folder / "ZXG.blk").write_bytes(b"")
        self.service.refresh()
        self.assertEqual(self.service.quotes(requested).quotes, {})
        self.tq.get_pricevol.assert_called_once()

    def test_intraday_moves_and_half_up_rounding(self):
        prices = {
            "600001.SH": "8.01",  # 0.125%
            "600002.SH": "7.99",  # -0.125%
            "600003.SH": "8.00",
            "600004.SH": "7.20",
        }
        self.prepare_quotes(prices)
        self.tq.get_market_snapshot.side_effect = lambda stock_code, field_list=None: {
            "Now": prices[stock_code], "LastClose": "8.00"
        }
        result = self.service.quotes(list(prices))
        self.assertEqual(result.quotes, {
            "600001.SH": 0.13, "600002.SH": -0.13, "600003.SH": 0.0, "600004.SH": -10.0,
        })

    def test_native_speed_is_already_a_percentage_and_keeps_real_zero(self):
        a, b, c, d = symbols = ["600150.SH", "000795.SZ", "603906.SH", "HSI.HI"]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"[HQ]\r\nZFPeriod_ZH=5\r\nZFPeriod=3\r\n")
        speeds = {a: "0.08", b: "-1.19", c: "0.00", d: "0.03"}
        self.tq.get_market_snapshot.side_effect = lambda symbol, fields: {
            "Now": "10", "LastClose": "10", "Before5MinNow": "7", "Zangsu": speeds[symbol],
        }
        result = self.service.quotes(symbols)
        self.assertEqual(result.speed_3m, {a: 0.08, b: -1.19, c: 0, d: 0.03})
        self.assertEqual(result.quotes, dict.fromkeys(symbols, 0.0))
        self.tq.get_market_data.assert_not_called()
        self.assertEqual(self.tq.get_market_snapshot.call_count, len(symbols))

    def test_bad_or_different_period_speed_never_overwrites_daily_move(self):
        symbols = ["600001.SH", "600002.SH", "600003.SH", "600004.SH", "600005.SH"]
        self.prepare_quotes(symbols)
        config = self.folder.parent / "user.ini"
        config.write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot.side_effect = [
            {"Now": "9", "LastClose": "10", **row}
            for row in ({}, {"Zangsu": None}, {"Zangsu": "-"}, {"Zangsu": "NaN"}, {"Zangsu": "inf"})
        ]
        result = self.service.quotes(symbols)
        self.assertEqual(result.quotes, dict.fromkeys(symbols, -10.0))
        self.assertEqual(result.speed_3m, {})
        config.write_bytes(b"ZFPeriod_ZH=3\nZFPeriod=5\n")
        self.tq.get_pricevol.return_value = {s: {"Now": "9", "LastClose": "10", "Zangsu": "1.23"}
                                            for s in symbols}
        result = self.service.quotes(symbols)
        self.assertEqual(result.quotes, dict.fromkeys(symbols, -10.0))
        self.assertEqual(result.speed_3m, {})

    def test_close_uses_tdx_speed_alongside_valid_daily_bar(self):
        a, b = symbols = ["002432.SZ", "600150.SH"]
        self.prepare_quotes(symbols, hour=16)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot.return_value = {"Now": "11", "LastClose": "10", "Zangsu": "0.03"}
        self.tq.get_market_data.return_value = {"Close": pd.DataFrame({
            a: [9.5], b: [float("nan")],
        }, index=pd.to_datetime(["2026-12-30"]))}
        result = self.service.quotes(symbols)
        self.assertEqual(result.quotes, {a: -5.0})
        self.assertEqual(result.prices, {a: 9.5})
        self.assertEqual(result.previous, {a: 10.0})
        self.assertEqual(result.speed_3m, {a: 0.03})
        self.assertEqual(self.tq.get_market_data.call_count, 1)
        self.assertEqual(self.tq.get_market_data.call_args.kwargs["period"], "1d")

    def test_hidden_board_uses_batch_prices_and_loads_speed_when_shown(self):
        symbol = "600150.SH"
        self.prepare_quotes([symbol])
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_pricevol.return_value = {symbol: {"Now": "11", "LastClose": "10"}}
        self.tq.get_market_snapshot.return_value = {"Now": "11", "LastClose": "10", "Zangsu": "0.08"}
        self.tq.get_more_info.return_value = {"HqDate": "20261230", "ZTPrice": "11", "DTPrice": "9"}
        hidden = self.service.quotes([symbol], include_speed=False)
        self.tq.get_market_snapshot.assert_not_called()
        self.assertEqual(hidden.speed_3m, {})
        self.assertEqual(hidden.limits, {symbol: 1})
        shown = self.service.quotes([symbol])
        self.assertEqual(shown.speed_3m, {symbol: 0.08})
        self.assertEqual(shown.quotes, hidden.quotes)
        self.assertEqual(shown.limits, hidden.limits)

    def test_single_view_intraday_uses_raw_tdx_minutes_and_skips_lunch(self):
        a, b = symbols = ["600150.SH", "000795.SZ"]
        self.prepare_quotes(symbols, hour=14)
        self.tq.get_pricevol.return_value = {s: {"Now": 11, "LastClose": 10} for s in symbols}
        stamps = pd.to_datetime([
            "2026-12-29 15:00", "2026-12-30 09:31", "2026-12-30 09:33", "2026-12-30 11:30",
            "2026-12-30 12:01", "2026-12-30 13:01", "2026-12-30 14:30", "2026-12-30 15:00",
        ])
        self.tq.get_market_data.return_value = {
            "Open": pd.DataFrame({a: [999, 10.02, 0, 0, 0, 0, 0, 0]}, index=stamps),
            "Close": pd.DataFrame({
                a: [999, 10.31, 10.33, 10.44, 999, 10.57, 11.0, 999],
                b: [999, 0, -1, float("nan"), 999, float("inf"), None, 999],
            }, index=stamps),
        }
        self.assertEqual(self.service.quotes(symbols).intraday, {})
        self.tq.get_market_data.assert_not_called()
        result = self.service.quotes([a, b, a, "000111.SZ"], include_intraday=True)
        self.tq.get_market_data.assert_called_once_with(
            field_list=["Open", "Close"], stock_list=symbols, period="1m", count=240, fill_data=False,
        )
        line = [None] * 241
        line[0], line[1], line[3] = 10.02, 10.31, 10.33
        line[120], line[121], line[210] = 10.44, 10.57, 11.0
        self.assertEqual(result.intraday, {a: line})
        self.assertEqual(result.quotes, {a: 10, b: 10})

    def test_after_hours_flat_intraday_is_real_and_respects_session_date(self):
        symbol = "002912.SZ"
        self.prepare_quotes([symbol], hour=17)
        self.tq.get_pricevol.return_value = {symbol: {"LastClose": 26}}
        daily = {"Close": pd.DataFrame({symbol: [28.44]}, index=pd.to_datetime(["2026-12-30"]))}
        def bars(day):
            stamps = pd.date_range(day + " 09:31", periods=120, freq="min").append(
                pd.date_range(day + " 13:01", periods=120, freq="min"))
            frame = pd.DataFrame({symbol: [28.44] * 240}, index=stamps)
            return {"Open": frame, "Close": frame}

        self.tq.get_market_data.side_effect = [daily, bars("2026-12-30"), daily, bars("2026-12-29")]
        row = self.service.quotes([symbol], include_intraday=True)
        self.assertEqual(row.intraday[symbol], [28.44] * 241)
        self.assertEqual(self.service.quotes([symbol], include_intraday=True).intraday, {})

    def test_missing_minute_feed_keeps_existing_quotes_limits_and_speed(self):
        symbol = "600150.SH"
        self.prepare_quotes([symbol])
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot.return_value = {"Now": "11", "LastClose": "10", "Zangsu": "0.08"}
        self.tq.get_more_info.return_value = {"HqDate": "20261230", "ZTPrice": "11", "DTPrice": "9"}
        self.tq.get_market_data.side_effect = RuntimeError("minute feed unavailable")
        result = self.service.quotes([symbol], include_intraday=True)
        self.assertEqual(result.intraday, {})
        self.assertEqual(result.speed_3m, {symbol: 0.08})
        self.assertEqual(result.quotes, {symbol: 10})
        self.assertEqual(result.limits, {symbol: 1})

    def test_invalid_quotes_are_not_flat_prices(self):
        invalid = [None, "", "0", "-1", float("nan"), float("inf"), "-Infinity"]
        pairs = [(x, "10") for x in invalid] + [("10", x) for x in invalid]
        quotes = {f"600{i:03}.SH": {"Now": now, "LastClose": prev}
                  for i, (now, prev) in enumerate(pairs)}
        quotes["000001.SZ"] = {"Now": "10", "LastClose": "10"}
        self.prepare_quotes(quotes)
        self.tq.get_market_snapshot.side_effect = lambda stock_code, field_list=None: quotes[stock_code]
        result = self.service.quotes(list(quotes))
        self.assertEqual(result.quotes, {"000001.SZ": 0.0})
        self.assertEqual(result.prices, {"000001.SZ": 10.0})
        self.assertEqual(result.previous, {"000001.SZ": 10.0})

    def test_after_close_uses_session_close_and_snapshot_previous_close(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol], hour=16)
        self.tq.get_market_snapshot.return_value = {"Now": "11.00", "LastClose": "10.00"}
        self.tq.get_market_data.return_value = {
            "Close": pd.DataFrame({symbol: [9.50]}, index=pd.to_datetime(["2026-12-30"]))
        }
        result = self.service.quotes([symbol])
        self.assertFalse(result.live)
        self.assertEqual(result.quotes, {symbol: -5.0})

    def test_after_close_does_not_use_stale_daily_bar(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol], hour=16)
        self.tq.get_market_snapshot.return_value = {"Now": "0", "LastClose": "10.00"}
        self.tq.get_market_data.return_value = {
            "Close": pd.DataFrame({symbol: [9.50]}, index=pd.to_datetime(["2026-12-29"]))
        }
        result = self.service.quotes([symbol])
        self.assertNotIn(symbol, result.quotes)
        self.assertEqual(result.prices, {})
        self.assertEqual(result.previous, {})

    def test_match_tdx_limit_price_and_remove_flag_when_reopened(self):
        a, b, c = symbols = ["600001.SH", "000002.SZ", "300003.SZ"]
        self.prepare_quotes(symbols)
        batch = {
            a: {"Now": "7.93", "LastClose": "7.21"},
            b: {"Now": "6.11", "LastClose": "6.79"},
            c: {"Now": "11.00", "LastClose": "10.00"},
        }
        self.tq.get_pricevol.return_value = batch
        self.tq.get_more_info.side_effect = [
            {"HqDate": "20261230", "ZTPrice": "7.93", "DTPrice": "6.49"},
            {"HqDate": "20261230", "ZTPrice": "7.47", "DTPrice": "6.11"},
            {"HqDate": "20261230", "ZTPrice": "12.00", "DTPrice": "8.00"},
        ]
        first = self.service.quotes(symbols)
        self.assertEqual(first.limits, {a: 1, b: -1})
        self.assertEqual(first.quotes[c], 10)
        batch[a]["Now"] = "7.92"
        batch[b]["Now"] = "6.12"
        self.assertEqual(self.service.quotes(symbols).limits, {})
        self.tq.get_market_snapshot.assert_not_called()
        self.assertEqual(self.tq.get_more_info.call_count, 3)
        self.assertEqual(self.tq.get_pricevol.call_count, 2)

    def test_individual_limits_use_each_price_band_even_when_percent_is_rounded(self):
        # 个股的当日限价由 TQ 提供，同样的涨跌幅不一定对应相同的状态。
        cases = {
            # 昨收、现价、涨停价、跌停价、期望涨跌停标记
            "600001.SH": ("7.21", "7.93", "7.93", "6.49", 1),
            "000002.SZ": ("6.79", "6.11", "7.47", "6.11", -1),
            "300003.SZ": ("7.21", "8.65", "8.65", "5.77", 1),
            "688004.SH": ("7.21", "5.77", "8.65", "5.77", -1),
            "920005.BJ": ("7.21", "9.37", "9.37", "5.05", 1),
            "000006.SZ": ("7.21", "6.85", "7.57", "6.85", -1),
            "300007.SZ": ("10", "11", "12", "8", 0),
            "688008.SH": ("10", "9", "12", "8", 0),
            "600009.SH": ("909", "999.89", "999.90", "818.10", 0),
            "600010.SH": ("909", "818.11", "999.90", "818.10", 0),
        }
        self.prepare_quotes(cases)
        self.tq.get_pricevol.return_value = {
            s: {"LastClose": row[0], "Now": row[1]} for s, row in cases.items()
        }
        self.tq.get_more_info.side_effect = lambda symbol, fields: {
            "HqDate": "20261230", "ZTPrice": cases[symbol][2], "DTPrice": cases[symbol][3]
        }
        result = self.service.quotes(list(cases))
        self.assertEqual(result.limits, {s: row[4] for s, row in cases.items() if row[4]})
        self.assertEqual(result.prices, {s: float(row[1]) for s, row in cases.items()})
        self.assertEqual(result.previous, {s: float(row[0]) for s, row in cases.items()})
        self.assertEqual(result.quotes["600001.SH"], 9.99)
        self.assertEqual(result.quotes["300003.SZ"], 19.97)
        self.assertEqual(result.quotes["600009.SH"], 10.0)
        self.assertEqual(result.quotes["600010.SH"], -10.0)

    def test_daily_close_float_noise_does_not_hide_limits_or_include_adjacent_prices(self):
        a, b, c, d = symbols = ["600001.SH", "000002.SZ", "600003.SH", "000004.SZ"]
        self.prepare_quotes(symbols, hour=16)
        self.tq.get_pricevol.return_value = {s: {"LastClose": "10.00"} for s in symbols}
        self.tq.get_market_data.return_value = {"Close": pd.DataFrame({
            a: [10.999999999999998], b: [9.000000000000002], c: [10.999], d: [9.001],
        }, index=pd.to_datetime(["2026-12-30"]))}
        self.tq.get_more_info.return_value = {"HqDate": "20261230", "ZTPrice": "11", "DTPrice": "9"}
        self.assertEqual(self.service.quotes(symbols).limits, {a: 1, b: -1})

    def test_limits_require_valid_price_and_matching_date(self):
        symbols = ["600001.SH", "000002.SZ", "300003.SZ", "600004.SH"]
        self.prepare_quotes(symbols)
        self.tq.get_pricevol.return_value = {s: {"Now": "11", "LastClose": "10"} for s in symbols}
        self.tq.get_more_info.side_effect = [
            {"HqDate": "20261229", "ZTPrice": "11"},
            {"HqDate": "20261230", "ZTPrice": "-"},
            {}, RuntimeError(),
        ]
        result = self.service.quotes(symbols)
        self.assertEqual(result.limits, {})
        self.assertEqual(result.quotes, dict.fromkeys(symbols, 10.0))

    def test_limit_uses_daily_close_after_hours_and_expires_next_day(self):
        s = "600001.SH"
        self.prepare_quotes([s], hour=16)
        self.tq.get_pricevol.return_value = {s: {"Now": "11", "LastClose": "10"}}
        self.tq.get_market_data.return_value = {
            "Close": pd.DataFrame({s: [9.0]}, index=pd.to_datetime(["2026-12-30"]))
        }
        self.tq.get_more_info.return_value = {"HqDate": "20261230", "ZTPrice": "11", "DTPrice": "9"}
        self.assertEqual(self.service.quotes([s]).limits, {s: -1})
        self.tq.get_trading_calendar.return_value = ["20261230", "20261231"]
        self.tq.get_more_info.return_value = {"HqDate": "20261231", "ZTPrice": "12", "DTPrice": "8"}
        tomorrow = datetime(2026, 12, 31, 10, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=tomorrow):
            self.assertEqual(self.service.quotes([s]).limits, {})
        self.assertEqual(self.tq.get_more_info.call_count, 2)

    def test_batch_snapshot_groups_markets_and_preserves_native_zero(self):
        groups = [["600001.SH", "000002.SZ", "920003.BJ"], ["00700.HK", "HSI.HI"], ["AAPL.US"]]
        symbols = [s for group in groups for s in group]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot_batch.side_effect = lambda stock_list, field_list: {
            s: {"Now": 10, "LastClose": 10, "Zangsu": "0.00" if s == symbols[0] else "-0.08"}
            for s in stock_list
        }
        result = self.service.quotes(symbols)
        calls = self.tq.get_market_snapshot_batch.call_args_list
        self.assertEqual([call.kwargs["stock_list"] for call in calls], groups)
        self.assertTrue(all("Zangsu" in call.kwargs["field_list"] for call in calls))
        self.assertEqual(result.speed_3m, {s: 0 if s == symbols[0] else -0.08 for s in symbols})
        self.assertEqual(result.quotes, dict.fromkeys(symbols, 0))
        self.assertEqual(result.prices, dict.fromkeys(groups[0], 10))
        self.assertEqual(result.previous, dict.fromkeys(groups[0], 10))
        self.tq.get_market_snapshot.assert_not_called()
        self.tq.get_pricevol.assert_not_called()

    def test_batch_fills_only_missing_rows_and_skips_cached_limits(self):
        a, b, c = symbols = ["600001.SH", "000002.SZ", "300003.SZ"]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        snapshots = {a: {"Now": 11, "LastClose": 10, "Zangsu": 0},
                     b: {"Now": 9, "LastClose": 10}}
        self.tq.get_market_snapshot_batch.return_value = snapshots
        self.tq.get_market_snapshot.side_effect = [{"Zangsu": -1}, {"Now": 11, "LastClose": 10, "Zangsu": 1}]
        limit = {"HqDate": 20261230, "ZTPrice": 11, "DTPrice": 9}
        self.tq.get_more_info_batch.side_effect = [{a: limit, c: {**limit, "HqDate": "20261229"}}, {c: limit}]
        self.tq.get_more_info.return_value = limit
        result = self.service.quotes(symbols)
        self.assertEqual(result.speed_3m, {a: 0, b: -1, c: 1})
        self.assertEqual(result.limits, {a: 1, b: -1})
        self.assertEqual([call.args[0] for call in self.tq.get_market_snapshot.call_args_list], [b, c])
        self.tq.get_more_info.assert_called_once_with(b, ["HqDate", "ZTPrice", "DTPrice"])
        self.tq.get_pricevol.return_value = {s: {"Now": 11 if s == c else 10.5, "LastClose": 10} for s in symbols}
        self.assertEqual(self.service.quotes(symbols, include_speed=False).limits, {})
        self.tq.get_more_info_batch.assert_called_once()
        with patch("app.providers.tdx_quotes.market_now", return_value=result.updated_at + timedelta(minutes=1)):
            self.assertEqual(self.service.quotes(symbols, include_speed=False).limits, {c: 1})
        calls = self.tq.get_more_info_batch.call_args_list
        self.assertEqual([call.kwargs["stock_list"] for call in calls], [symbols, [c]])
        self.tq.get_market_snapshot_batch.assert_called_once()

    def test_empty_or_failed_batches_do_not_retry_every_symbol(self):
        symbols = [f"600{i:03}.SH" for i in range(80)]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot_batch.side_effect = [{}, RuntimeError("offline")]
        self.tq.get_pricevol.return_value = {s: {"Now": 11, "LastClose": 10} for s in symbols}
        self.tq.get_more_info_batch.side_effect = [OSError("offline"), {}]
        for _ in range(2):
            result = self.service.quotes(symbols)
            self.assertEqual(result.quotes, dict.fromkeys(symbols, 10))
            self.assertEqual(result.speed_3m, {})
            self.assertEqual(result.limits, {})
        self.assertEqual(self.tq.get_pricevol.call_count, 2)
        self.tq.get_more_info_batch.assert_called_once()
        self.tq.get_market_snapshot.assert_not_called()
        self.tq.get_more_info.assert_not_called()

    def test_invalid_snapshot_fields_use_only_one_batch_price_fallback(self):
        a, b, c = symbols = ["600001.SH", "000002.SZ", "920003.BJ"]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_market_snapshot_batch.return_value = {
            a: {"Now": "", "LastClose": "10", "Open": "10.5", "Zangsu": 0},
            b: {"Now": "10", "LastClose": None, "Open": 0, "Zangsu": 0},
            c: {"Now": 10, "LastClose": 10, "Open": "NaN", "Zangsu": 0},
        }
        self.tq.get_pricevol.return_value = {
            a: {"Now": 10, "LastClose": 99}, b: {"Now": 99, "LastClose": 10},
        }
        result = self.service.quotes(symbols)
        self.assertEqual(result.quotes, dict.fromkeys(symbols, 0))
        self.assertEqual(result.opens, {a: 10.5})
        self.assertEqual(result.speed_3m, dict.fromkeys(symbols, 0))
        self.tq.get_pricevol.assert_called_once_with(stock_list=[a, b])
        self.tq.get_market_snapshot.assert_not_called()

    def test_empty_intraday_batch_signals_retry_and_does_not_cache_missing_data(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_pricevol.side_effect = [{}, {symbol: {"Now": 10, "LastClose": 10}}]
        empty = self.service.quotes([symbol], shared=True)
        self.assertFalse(empty.live)
        self.assertIsNone(empty.updated_at)
        self.assertIsNone(empty.next_refresh_in)
        self.assertEqual(empty.quotes, {})
        self.assertEqual(self.service.quotes([symbol], shared=True).quotes, {symbol: 0})
        self.assertEqual(self.tq.get_pricevol.call_count, 2)

    def test_missing_limit_date_delays_retry_without_blocking_prices(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_pricevol.return_value = {symbol: {"Now": 11, "LastClose": 10}}
        self.tq.get_more_info_batch.side_effect = [
            {symbol: {"ZTPrice": "11", "DTPrice": "9"}},
            {symbol: {"HqDate": "20261230", "ZTPrice": "11", "DTPrice": "9"}},
        ]
        result = self.service.quotes([symbol], shared=True)
        self.assertEqual(result.limits, {})
        with patch("app.providers.tdx_quotes.market_now", return_value=result.updated_at + timedelta(seconds=59)) as clock:
            fresh = self.service.quotes([symbol], shared=True)
            self.assertEqual(fresh.prices, {symbol: 11})
            self.assertEqual(fresh.limits, {})
            self.tq.get_more_info_batch.assert_called_once()
            clock.return_value += timedelta(seconds=1)
            self.assertEqual(self.service.quotes([symbol], shared=True).limits, {symbol: 1})
        self.assertEqual(self.tq.get_pricevol.call_count, 3)
        self.assertEqual(self.tq.get_more_info_batch.call_count, 2)

    def test_sparse_batches_cap_single_requests_even_on_success(self):
        symbols = [f"600{i:03}.SH" for i in range(80)]
        self.prepare_quotes(symbols)
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        row = {"Now": 11, "LastClose": 10, "Zangsu": 0.5}
        info = {"HqDate": "20261230", "ZTPrice": 11, "DTPrice": 9}
        self.tq.get_market_snapshot_batch.return_value = {symbols[0]: row}
        self.tq.get_market_snapshot.return_value = row
        self.tq.get_pricevol.return_value = dict.fromkeys(symbols, {"Now": 11, "LastClose": 10})
        self.tq.get_more_info_batch.return_value = {symbols[0]: info}
        self.tq.get_more_info.return_value = info
        result = self.service.quotes(symbols)
        self.assertEqual(result.quotes, dict.fromkeys(symbols, 10))
        self.assertEqual(result.speed_3m, dict.fromkeys(symbols[:4], 0.5))
        self.assertEqual(result.limits, dict.fromkeys(symbols[:4], 1))
        self.assertEqual(self.tq.get_market_snapshot.call_count, 3)
        self.assertEqual(self.tq.get_more_info.call_count, 3)
        self.tq.get_pricevol.assert_called_once_with(stock_list=symbols[4:])

    def test_shared_overlapping_requests_query_only_new_symbols_within_one_second(self):
        a, b, c = symbols = ["600001.SH", "000002.SZ", "300003.SZ"]
        self.prepare_quotes(symbols)
        self.tq.get_pricevol.side_effect = [
            {a: {"Now": 10, "LastClose": 10}, b: {"Now": 11, "LastClose": 10}},
            {c: {"Now": 9, "LastClose": 10}},
        ]
        self.tq.get_more_info_batch.return_value = {
            s: {"HqDate": "20261230", "ZTPrice": 11, "DTPrice": 9} for s in (b, c)
        }
        first = self.service.quotes([a, b], shared=True)
        with patch("app.providers.tdx_quotes.market_now", return_value=first.updated_at + timedelta(milliseconds=500)):
            second = self.service.quotes([b, c, b], shared=True)
            combined = self.service.quotes(symbols, shared=True)
        self.assertEqual(second.quotes, {b: 10, c: -10})
        self.assertEqual(second.prices, {b: 11, c: 9})
        self.assertEqual(second.previous, {b: 10, c: 10})
        self.assertEqual(second.limits, {b: 1, c: -1})
        self.assertEqual(combined.quotes, {a: 0, b: 10, c: -10})
        self.assertEqual(combined.prices, {a: 10, b: 11, c: 9})
        self.assertEqual(combined.previous, dict.fromkeys(symbols, 10))
        self.assertEqual(combined.updated_at, first.updated_at)
        self.assertEqual([call.kwargs["stock_list"] for call in self.tq.get_pricevol.call_args_list], [[a, b], [c]])
        self.tq.get_trading_calendar.assert_called_once()

    def test_shared_price_only_cache_fetches_native_speed_when_shown(self):
        symbol = "600150.SH"
        self.prepare_quotes([symbol])
        (self.folder.parent / "user.ini").write_bytes(b"ZFPeriod=3\n")
        self.tq.get_pricevol.return_value = {symbol: {"Now": 10, "LastClose": 10}}
        self.tq.get_market_snapshot_batch.return_value = {
            symbol: {"Now": 10, "LastClose": 10, "Zangsu": 0, "Open": "9.85"},
        }
        hidden = self.service.quotes([symbol], shared=True, include_speed=False)
        self.assertEqual(hidden.speed_3m, {})
        self.assertEqual(hidden.opens, {})
        self.tq.get_market_snapshot_batch.assert_not_called()
        shown = self.service.quotes([symbol], shared=True)
        self.assertEqual(shown.speed_3m, {symbol: 0})
        self.assertEqual(shown.opens, {symbol: 9.85})
        self.assertIn("Open", self.tq.get_market_snapshot_batch.call_args.kwargs["field_list"])
        self.assertEqual(self.service.quotes([symbol], shared=True), shown)
        self.assertEqual(self.service.quotes([symbol], shared=True, include_speed=False).speed_3m, {})
        self.tq.get_market_snapshot_batch.assert_called_once()
        self.tq.get_pricevol.assert_called_once()

    def test_shared_minute_lines_refresh_separately_from_prices(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_pricevol.side_effect = [
            {symbol: {"Now": price, "LastClose": 10}} for price in (11, 10.5, 10.6)
        ]
        self.tq.get_more_info_batch.return_value = {symbol: {"HqDate": "20261230", "ZTPrice": 11, "DTPrice": 9}}
        times = pd.to_datetime(["2026-12-30 10:30", "2026-12-30 10:31"])
        self.tq.get_market_data.return_value = {"Close": pd.DataFrame({symbol: [11, 10.6]}, index=times)}
        start = datetime(2026, 12, 30, 10, 30, 58, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=start) as clock:
            first = self.service.quotes([symbol], shared=True, include_intraday=True)
            self.assertEqual(first.intraday[symbol][60:62], [11, None])
            self.assertEqual(first.limits, {symbol: 1})
            clock.return_value += timedelta(milliseconds=1500)
            changed = self.service.quotes([symbol], shared=True, include_intraday=True)
            self.assertEqual(changed.intraday, first.intraday)
            self.assertEqual(changed.quotes, {symbol: 5.0})
            self.assertEqual(changed.prices, {symbol: 10.5})
            self.assertEqual(changed.previous, {symbol: 10.0})
            self.assertEqual(changed.limits, {})
            self.tq.get_market_data.assert_called_once()
            clock.return_value += timedelta(milliseconds=500)
            next_minute = self.service.quotes([symbol], shared=True, include_intraday=True)
            self.assertEqual(next_minute.intraday[symbol][60:62], [11, 10.6])
            self.assertEqual(next_minute.quotes, {symbol: 6.0})
        self.assertEqual(self.tq.get_market_data.call_count, 2)
        self.assertEqual(self.tq.get_pricevol.call_count, 3)
        self.tq.get_more_info_batch.assert_called_once()

    def test_shared_preopen_cache_expires_at_auction_even_within_one_second(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_trading_calendar.return_value = ["20261228", "20261229", "20261230"]
        self.tq.get_market_data.return_value = {"Close": pd.DataFrame(
            {symbol: [10, 11]}, index=pd.to_datetime(["2026-12-28", "2026-12-29"]),
        )}
        self.tq.get_market_snapshot_batch.return_value = {
            symbol: {"Buyp": [11], "Sellp": [11], "Now": 0, "LastClose": 11},
        }
        opening = datetime(2026, 12, 30, 9, 15, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=opening - timedelta(milliseconds=200)) as clock:
            before = self.service.quotes([symbol], shared=True)
            self.assertFalse(before.live)
            self.assertFalse(before.auction)
            self.assertEqual(before.next_refresh_in, 1)
            self.assertEqual(before.quotes, {symbol: 10.0})
            self.assertEqual(before.prices, {symbol: 11.0})
            self.assertEqual(before.previous, {symbol: 10.0})
            self.tq.get_pricevol.assert_not_called()
            self.tq.get_more_info_batch.assert_not_called()
            self.tq.get_more_info.assert_not_called()
            clock.return_value = opening
            live = self.service.quotes([symbol], shared=True)
            self.assertTrue(live.live)
            self.assertTrue(live.auction)
            self.assertEqual(live.quotes, {symbol: 0.0})
            self.assertEqual(live.prices, {symbol: 11.0})
            self.assertEqual(live.previous, {symbol: 11.0})
            self.assertEqual(live.updated_at, opening)
        self.tq.get_market_data.assert_called_once()
        self.tq.get_market_snapshot_batch.assert_called_once()

    def test_auction_prefers_equal_positive_bid_and_ask_then_valid_now(self):
        a, b, c, d = symbols = ["600001.SH", "000002.SZ", "920003.BJ", "300004.SZ"]
        self.prepare_quotes(symbols)
        self.tq.get_market_snapshot_batch.return_value = {
            a: {"LastClose": 10, "Buyp": ["10.50", 9], "Sellp": [10.5, 11], "Now": 9},
            b: {"LastClose": 10, "Buyp": [11], "Sellp": [12], "Now": 9},
            c: {"LastClose": 10, "Buyp": [0], "Sellp": [0], "Now": 0, "Open": 10},
            d: {"LastClose": 10, "Buyp": [10], "Sellp": [10.01], "Now": None},
        }
        now = datetime(2026, 12, 30, 9, 20, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=now):
            result = self.service.quotes(symbols, include_speed=False, include_intraday=True, shared=True)
            self.assertEqual(self.service.quotes([a], include_speed=False, shared=True).prices, {a: 10.5})
        self.assertTrue(result.live)
        self.assertTrue(result.auction)
        self.assertEqual(result.quotes, {a: 5, b: -10})
        self.assertEqual(result.prices, {a: 10.5, b: 9})
        self.assertEqual(result.previous, {a: 10, b: 10})
        self.assertEqual(result.intraday, {})
        self.tq.get_market_data.assert_not_called()
        self.tq.get_market_snapshot_batch.assert_called_once()
        self.assertTrue({"Buyp", "Sellp"} <= set(self.tq.get_market_snapshot_batch.call_args.kwargs["field_list"]))

    def test_auction_no_matching_or_traded_price_stays_live_without_previous_day_values(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_market_snapshot_batch.return_value = {
            symbol: {"LastClose": 10, "Buyp": [], "Sellp": [10], "Now": 0},
        }
        now = datetime(2026, 12, 30, 9, 16, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=now):
            result = self.service.quotes([symbol], include_intraday=True)
        self.assertTrue(result.live)
        self.assertTrue(result.auction)
        self.assertEqual(result.prices, {})
        self.assertEqual(result.quotes, {})
        self.assertEqual(result.limits, {})
        self.assertEqual(result.intraday, {})
        self.tq.get_market_data.assert_not_called()

    def test_auction_switches_to_now_then_open_then_match_at_0925(self):
        a, b, c = symbols = ["600001.SH", "000002.SZ", "920003.BJ"]
        self.prepare_quotes(symbols)
        row = {"LastClose": 10, "Buyp": [10.5], "Sellp": [10.5]}
        self.tq.get_market_snapshot_batch.return_value = {
            a: {**row, "Now": 11, "Open": 10.8},
            b: {**row, "Now": 0, "Open": 10.4},
            c: {**row, "Now": 0, "Open": 0},
        }
        match = datetime(2026, 12, 30, 9, 25, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=match - timedelta(milliseconds=200)) as clock:
            before = self.service.quotes(symbols, shared=True)
            self.assertEqual(before.prices, dict.fromkeys(symbols, 10.5))
            clock.return_value = match
            after = self.service.quotes(symbols, shared=True)
        self.assertTrue(after.live)
        self.assertTrue(after.auction)
        self.assertEqual(after.prices, {a: 11, b: 10.4, c: 10.5})
        self.assertEqual(after.quotes, {a: 10, b: 4, c: 5})
        self.assertEqual(self.tq.get_market_snapshot_batch.call_count, 2)
        self.tq.get_market_data.assert_not_called()

    def test_auction_does_not_leak_across_0930_or_limit_normal_quotes(self):
        symbol = "600001.SH"
        self.prepare_quotes([symbol])
        self.tq.get_market_snapshot_batch.return_value = {
            symbol: {"LastClose": 10, "Now": 0, "Open": 10.2, "Buyp": [10.5], "Sellp": [10.5]},
        }
        self.tq.get_pricevol.return_value = {symbol: {"Now": 10.3, "LastClose": 10}}
        opening = datetime(2026, 12, 30, 9, 30, tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_quotes.market_now", return_value=opening - timedelta(milliseconds=200)) as clock:
            before = self.service.quotes([symbol], shared=True, include_speed=False)
            self.assertTrue(before.auction)
            self.assertEqual(before.prices, {symbol: 10.2})
            clock.return_value = opening
            live = self.service.quotes([symbol], shared=True, include_speed=False)
        self.assertTrue(live.live)
        self.assertFalse(live.auction)
        self.assertEqual(live.prices, {symbol: 10.3})
        self.assertEqual(live.updated_at, opening)
        self.tq.get_pricevol.assert_called_once()
