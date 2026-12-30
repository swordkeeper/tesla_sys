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
        (self.folder / "ZXG.blk").write_bytes(b"0000002\r\n")
        self.tq = Mock()
        self.catalog = [{"Code": "A", "Name": "甲"}]
        self.members = {"A": [{"Code": "000001.SH", "Name": "测试"}]}
        self.tq.get_user_sector.return_value = self.catalog
        self.tq.get_stock_list_in_sector.side_effect = self.read_members
        loader = patch("app.providers.tdx_sectors._load_client", return_value=self.tq)
        self.load_client = loader.start()
        self.addCleanup(loader.stop)
        self.service = SectorService(self.settings)

    def read_members(self, code, block_type, list_type):
        self.assertEqual((block_type, list_type), (1, 1))
        return self.members[code]

    def test_only_custom_and_append_new_sectors(self):
        first = self.service.refresh()
        self.assertEqual([r.code for r in first.sectors], ["A"])
        self.catalog.insert(0, {"Code": "B-1", "Name": "乙"})
        self.members["B-1"] = []
        self.catalog[1]["Name"] = "改名"
        rows = self.service.refresh().sectors
        self.assertEqual([r.name for r in rows], ["改名", "乙"])
        self.assertEqual(rows[1].members, [])
        self.assertEqual(SectorService(self.settings).cached().sectors, rows)
        self.catalog.pop()
        self.assertEqual([r.code for r in self.service.refresh().sectors], ["B-1"])
        self.tq.get_sector_list.assert_not_called()

    def test_local_order_survives_restart_reorder_rename_delete_and_add(self):
        self.catalog.extend([{"Code": "B", "Name": "乙"}, {"Code": "C", "Name": "丙"}])
        self.members.update(B=[], C=[], D=[], E=[])
        original = self.service.refresh()
        before = (self.settings.data_dir / "tdx_sectors.json").read_bytes()
        changed = self.service.reorder(SectorOrder(codes=["C", "A", "B"]))
        self.assertEqual(changed.updated_at, original.updated_at)
        self.assertEqual((self.settings.data_dir / "tdx_sectors.json").read_bytes(), before)
        self.tq.get_user_sector.assert_called_once()
        restarted = SectorService(self.settings)
        self.assertEqual([s.code for s in restarted.cached().sectors], ["C", "A", "B"])
        self.catalog.reverse()
        self.assertEqual([s.code for s in restarted.refresh().sectors], ["C", "A", "B"])
        self.catalog[:] = [
            {"Code": "E", "Name": "戊"}, {"Code": "B", "Name": "乙改名"},
            {"Code": "D", "Name": "丁"}, {"Code": "C", "Name": "丙"},
        ]
        merged = restarted.refresh()
        self.assertEqual([s.name for s in merged.sectors], ["丙", "乙改名", "戊", "丁"])
        self.assertEqual(SectorService(self.settings).cached(), merged)
        # 删除后再次加入的代码视为新板块，不能复活原先的位置。
        self.catalog.insert(0, {"Code": "A", "Name": "甲"})
        self.assertEqual([s.code for s in restarted.refresh().sectors], ["C", "B", "E", "D", "A"])

    def test_reject_stale_or_duplicate_order_and_keep_previous_on_write_failure(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        first = self.service.refresh()
        for codes in (["A"], ["A", "A"], ["B", "X"]):
            with self.assertRaises(ValueError):
                self.service.reorder(SectorOrder(codes=codes))
        with patch("app.services.sector_service._save", side_effect=PermissionError()):
            with self.assertRaises(OSError):
                self.service.reorder(SectorOrder(codes=["B", "A"]))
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
        self.assertEqual([s.code for s in legacy.sectors], ["B", "A", "C"])
        self.assertEqual(legacy.pinned_count, 0)
        self.assertFalse(legacy.locked)
        order = SectorOrder(codes=["C", "B", "A"], pinned=["C", "B"], locked=True)
        locked = service.reorder(order)
        self.assertEqual(locked.pinned_count, 2)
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
        locked = self.service.reorder(SectorOrder(codes=["A", "B"], pinned=["A"], locked=True))
        for order in (
            SectorOrder(codes=["B", "A"], pinned=["B"], locked=True),
            SectorOrder(codes=["B", "A"], pinned=["B"], locked=False),
            SectorOrder(codes=["A", "B"], pinned=["A", "B"], locked=False),
            SectorOrder(codes=["A", "B"], pinned=[], locked=False),
            SectorOrder(codes=["A", "B"], pinned=["A"]),
        ):
            with self.subTest(order=order), self.assertRaises(ValueError):
                self.service.reorder(order)
        self.assertEqual(self.service.cached(), locked)
        self.assertEqual(SectorService(self.settings).cached(), locked)
        unlocked = self.service.reorder(SectorOrder(codes=["A", "B"], pinned=["A"], locked=False))
        self.assertFalse(unlocked.locked)
        self.assertEqual(unlocked.pinned_count, 1)
        changed = self.service.reorder(SectorOrder(codes=["B", "A"], pinned=[], locked=False))
        self.assertEqual(changed.pinned_count, 0)
        self.assertEqual(SectorService(self.settings).cached(), changed)

    def test_locked_catalog_sync_removes_deleted_pins_and_appends_new_sectors(self):
        self.catalog.extend([{"Code": "B", "Name": "乙"}, {"Code": "C", "Name": "丙"}])
        self.members.update(B=[], C=[], D=[])
        self.service.refresh()
        self.service.reorder(SectorOrder(codes=["B", "C", "A"], pinned=["B", "C"], locked=True))
        self.catalog[:] = [
            {"Code": "D", "Name": "丁"}, {"Code": "A", "Name": "甲"},
            {"Code": "C", "Name": "丙改名"},
        ]
        merged = self.service.refresh()
        self.assertEqual([s.name for s in merged.sectors], ["丙改名", "甲", "丁"])
        self.assertEqual(merged.pinned_count, 1)
        self.assertTrue(merged.locked)
        self.catalog.insert(0, {"Code": "B", "Name": "乙"})
        restored = SectorService(self.settings).refresh()
        self.assertEqual([s.code for s in restored.sectors], ["C", "A", "D", "B"])
        self.assertEqual(restored.pinned_count, 1)
        self.assertTrue(restored.locked)

    def test_reject_nonprefix_pins_and_keep_lock_on_save_failure(self):
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.members["B"] = []
        self.service.refresh()
        for pinned in (["B"], ["B", "A"], ["A", "A"], ["A", "X"]):
            with self.subTest(pinned=pinned), self.assertRaises(ValueError):
                self.service.reorder(SectorOrder(codes=["A", "B"], pinned=pinned))
        locked = self.service.reorder(SectorOrder(codes=["A", "B"], pinned=["A"], locked=True))
        with patch("app.services.sector_service._save", side_effect=PermissionError()):
            with self.assertRaises(OSError):
                self.service.reorder(SectorOrder(codes=["A", "B"], pinned=["A"], locked=False))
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
        self.assertEqual(len(self.service.cached().sectors[0].members), 1)
        self.tq.get_user_sector.assert_called_once()
        self.tq.get_stock_list_in_sector.assert_called_once()
        # 即便本地成员文件没变，主动刷新仍要读取通达信的最新内容。
        self.assertEqual(len(self.service.refresh().sectors[0].members), 2)
        self.assertEqual(self.tq.get_stock_list_in_sector.call_count, 2)

    def test_cross_market_and_empty_members(self):
        self.members["A"].append({"Code": "000002.SZ"})
        self.members["A"].reverse()
        (self.folder / "A.blk").write_bytes(b"0000002\r\n74#ABC\r\n1000001\r\n")
        rows = self.service.refresh().sectors
        self.assertEqual([s.symbol for s in rows[0].members], ["000002.SZ", "ABC.US", "000001.SH"])
        self.members["A"].clear()
        (self.folder / "A.blk").write_bytes(b"")
        self.assertEqual(self.service.refresh().sectors[0].members, [])
        self.assertEqual(SectorService(self.settings).cached().sectors[0].members, [])

    def test_cross_market_ot_is_not_duplicated_by_raw_file(self):
        self.members["A"] = [{"Code": "NK0Y.OT", "Name": "指数"}, {"Code": "ABC.US", "Name": "股票"}]
        (self.folder / "A.blk").write_bytes(b"12#NK0Y\r\n74#ABC\r\n16#UNKNOWN\r\n")
        members = self.service.refresh().sectors[0].members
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
        self.assertEqual(updated.sectors[0].members[0].name, "新名称")
        self.assertEqual(SectorService(self.settings).cached(), updated)

    def test_incomplete_read_preserves_previous_snapshot(self):
        first = self.service.refresh()
        self.catalog.append({"Code": "B", "Name": "乙"})
        self.tq.get_stock_list_in_sector.side_effect = [self.members["A"], RuntimeError()]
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
        self.assertEqual(self.service.refresh().sectors, [])
        self.assertEqual(SectorService(self.settings).cached().sectors, [])

    def test_unwritable_data_directory_keeps_new_data_in_memory(self):
        # 用普通文件阻止创建子目录，在 Windows 和高权限环境下也能稳定模拟写失败。
        blocked = self.settings.data_dir.with_name("blocked")
        blocked.touch()
        service = SectorService(self.settings.model_copy(update={"data_dir": blocked}))
        snapshot = service.refresh()
        self.assertFalse(snapshot.saved)
        self.assertEqual(snapshot.sectors[0].members[0].name, "测试")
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
        self.tq.get_market_snapshot.assert_called_once()
        self.tq.get_user_sector.assert_called_once()
        self.tq.get_stock_list_in_sector.assert_called_once()
        self.assertEqual(self.service.cached(), before)
        self.assertEqual(SectorService(self.settings).cached(), before)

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
        self.assertEqual(self.service.quotes(list(quotes)).quotes, {"000001.SZ": 0.0})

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
        self.assertNotIn(symbol, self.service.quotes([symbol]).quotes)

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
