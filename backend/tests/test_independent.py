"""验证独立服务、复用的桌面 TQ 会话以及离线时的本机文件后备。"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.providers.tdx_sectors import SectorUnavailable
from app.schemas.sector import SectorMember
from app.services.sector_service import SectorService


class IndependentFeedTest(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        folder = root / "T0002" / "blocknew"
        folder.mkdir(parents=True)
        (folder / "blocknew.cfg").write_bytes(b"")
        (folder / "ZXG.blk").write_bytes(b"1880008\r\n0399001\r\n1600001\r\n0000001\r\n")
        self.desktop = self.enterContext(patch("app.providers.tdx_sectors._load_client",
                                               side_effect=AssertionError("自动操作触及看盘客户端")))
        self.server = self.enterContext(patch("app.providers.tdx_independent._load_server"))
        self.configured = self.enterContext(patch("app.providers.tdx_independent._configured", return_value=True))
        self.service = SectorService(Settings(_env_file=None, data_dir=root / "data", tdx_dir=root))
        self.service.refresh()
        self.now = datetime(2026, 12, 31, 9, 30, 3, tzinfo=timezone(timedelta(hours=8)))
        for module in ("tdx_indices", "tdx_quotes", "tdx_local_quotes", "tdx_independent"):
            self.enterContext(patch("app.providers." + module + ".market_now", side_effect=lambda: self.now))
        self.sdk = self.server.return_value
        self.sdk.get_trading_dates.return_value = [20261229, 20261230, 20261231]
        self.sdk.get_more_info_batch.side_effect = lambda stock_list, field_list: {
            s: {"HqDate": "20261231", "ZTPrice": 11, "DTPrice": 9, "ZAF": -0.47} for s in stock_list
        }
        self.sdk.get_market_snapshot_batch.side_effect = lambda stock_list, field_list: {
            s: {"LastClose": 10, "Now": 10.2, "Open": 10.1, "Max": 10.2, "Min": 10, "Zangsu": 1}
            for s in stock_list
        }

    def tearDown(self):
        self.desktop.assert_not_called()

    def offline(self):
        self.configured.return_value = False
        return self.enterContext(patch("app.providers.tdx_sectors._load_client",
                                       side_effect=SectorUnavailable("未登录")))

    def test_disconnected_and_no_cache_returns_empty_samples_with_one_retry_budget(self):
        unavailable = self.offline()
        self.assertEqual(len(self.service.refresh().sectors[0].members), 4)
        indices = self.service.indices()
        self.assertTrue(indices.local_cache)
        self.assertFalse(indices.live)
        self.assertIsNone(indices.trade_date)
        self.assertEqual(indices.as_of, {})
        self.assertTrue(all(index.point is None for index in indices.indices))
        self.assertEqual(self.service.overview_stocks(), [])
        result = self.service.quotes(["600001.SH"], include_intraday=True)
        self.assertEqual(result.prices, {})
        self.assertTrue(result.local_cache)
        unavailable.assert_called_once()
        self.server.assert_not_called()
        self.configured.return_value = True
        self.assertEqual(self.service.indices().indices[0].point, 10.2)

    @patch("app.providers.tdx_local_quotes.read_previous", return_value={"600001.SH": 10})
    @patch("app.providers.tdx_local_quotes.read_minutes")
    def test_local_times_are_minute_ends_and_shared_across_pages(self, minutes, previous):
        self.offline()
        self.now = self.now.replace(hour=14, minute=20)
        line = [None] * 241
        line[6], line[121] = 10.1, 10.2
        minutes.return_value = {"600001.SH": line, "880008.SH": [None, 1178.6] + [None] * 239}
        index = self.service.indices()
        self.assertEqual(index.as_of["880008.SH"].strftime("%H:%M"), "09:31")
        self.assertEqual(index.indices[0].point, 1178.6)
        self.assertIsNone(index.indices[0].change_pct)
        self.assertIsNone(index.indices[0].open)
        result = self.service.quotes(["600001.SH", "000001.SZ"], include_intraday=True)
        self.assertEqual(result.as_of["600001.SH"].strftime("%H:%M"), "13:01")
        self.assertEqual(result.prices, {"600001.SH": 10.2})
        self.assertEqual(result.quotes, {"600001.SH": 2})
        self.assertEqual(result.intraday, {"600001.SH": line})
        self.assertFalse(result.live)
        self.assertFalse(result.speed_3m or result.limits or result.opens)
        self.assertEqual(self.service.overview_stocks()[0].as_of, result.as_of["600001.SH"])
        minutes.assert_called_once()
        previous.assert_called_once()
        self.now += timedelta(seconds=2)
        self.assertEqual(self.service.quotes(["600001.SH"]).intraday, {})
        minutes.assert_called_once()
        with patch("app.providers.tdx_local_quotes._signature", return_value=[(1, 2)]):
            self.now += timedelta(seconds=2)
            minutes.return_value = {"600001.SH": [None, 10.9] + [None] * 239}
            self.assertEqual(self.service.quotes(["600001.SH"]).prices, {"600001.SH": 10.9})
        self.now += timedelta(days=1)
        minutes.return_value = {}
        self.assertEqual(self.service.quotes(["600001.SH"]).prices, {})
        self.server.assert_not_called()

    @patch("app.providers.tdx_local_quotes.read_previous", return_value={"600001.SH": 10})
    @patch("app.providers.tdx_local_quotes.read_auction")
    def test_local_auction_keeps_seconds_and_is_cleared_at_open(self, auction, previous):
        self.offline()
        self.now = self.now.replace(minute=29, second=59, microsecond=900000)
        stamp = self.now.replace(minute=24, second=56, microsecond=0)
        auction.return_value = {"600001.SH": (10.2, stamp)}
        result = self.service.quotes(["600001.SH"], include_intraday=True)
        self.assertTrue(result.auction)
        self.assertEqual(result.as_of["600001.SH"], stamp)
        self.assertEqual(result.quotes, {"600001.SH": 2})
        self.assertFalse(result.intraday or result.opens or result.live)
        self.now += timedelta(milliseconds=100)
        opened = self.service.quotes(["600001.SH"])
        self.assertFalse(opened.prices or opened.auction or opened.as_of)
        self.server.assert_not_called()

    @patch("app.providers.tdx_local_quotes.read_previous", return_value={"600001.SH": 10})
    @patch("app.providers.tdx_local_quotes.read_minutes")
    def test_partial_overview_survives_empty_first_page(self, minutes, previous):
        self.offline()
        self.now = self.now.replace(minute=55)
        minutes.return_value = {"600001.SH": [None, 10.1] + [None] * 239}
        self.service.cached().sectors[0].members[:0] = [
            SectorMember(symbol=f"60{i:04d}.SH") for i in range(10, 410)
        ]
        self.assertEqual([s.symbol for s in self.service.overview_stocks()], ["600001.SH"])
        self.server.assert_not_called()

    def test_shared_desktop_uses_batch_snapshots_without_pricevol_or_single_queries(self):
        self.configured.return_value = False
        self.sdk.get_trading_calendar.return_value = ["20261230", "20261231"]
        with patch("app.providers.tdx_sectors._load_client", return_value=self.sdk) as load:
            self.service.refresh()
            load.assert_not_called()
            self.assertTrue(self.service.indices().live)
            self.assertEqual(len(self.service.overview_stocks()), 2)
            result = self.service.quotes(["600001.SH"], shared=True)
            self.assertTrue(result.live)
            self.assertEqual(result.prices, {"600001.SH": 10.2})
            self.assertEqual(result.speed_3m, {"600001.SH": 1})
            self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 2)
            self.now += timedelta(seconds=29)
            self.service.quotes(["600001.SH"], shared=True)
            self.service.indices()
            self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 2)
            self.now += timedelta(seconds=1)
            self.service.quotes(["600001.SH"], shared=True)
            self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 3)
            self.service.quotes(["600001.SH"], shared=True, force=True)
            self.service.indices(force=True)
            self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 5)
            self.sdk.get_more_info_batch.assert_called_once()
            self.sdk.get_market_snapshot.assert_not_called()
            self.sdk.get_pricevol.assert_not_called()
            self.server.assert_not_called()
            load.assert_called_once()
            self.service.close()
            self.sdk.close.assert_called_once()

    def test_independent_indices_and_real_stock_pool_only(self):
        result = self.service.indices()
        self.assertTrue(result.live)
        self.assertEqual(result.indices[0].prices[0], 10.1)
        self.assertEqual([s.symbol for s in self.service.overview_stocks()], ["600001.SH", "000001.SZ"])
        self.assertEqual(self.service.quotes(["600001.SH"]).quotes, {"600001.SH": 2})
        self.assertEqual(self.server.call_count, 1)

    def test_auto_across_minute_boundary_and_manual_bypass(self):
        self.now = self.now.replace(minute=46, second=52)
        self.service.indices()
        self.service.overview_stocks()
        self.now += timedelta(seconds=28)
        self.service.indices()
        self.service.overview_stocks()
        self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 2)
        self.service.indices(force=True)
        self.service.overview_stocks(force=True)
        self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 4)
        self.now += timedelta(seconds=2)
        self.service.indices()
        self.service.overview_stocks()
        self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 4)
        self.now += timedelta(seconds=28)
        self.service.indices()
        self.service.overview_stocks()
        self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, 6)

    @patch("app.providers.tdx_independent.monotonic")
    def test_cache_refresh_has_one_clock_for_indices_boards_and_manual_batches(self, clock):
        self.configured.return_value = False
        self.sdk.get_trading_calendar.return_value = ["20261230", "20261231"]
        with patch("app.providers.tdx_sectors._load_client", return_value=self.sdk):
            clock.return_value = 0
            self.service.indices()
            codes = self.sdk.get_market_snapshot_batch.call_args.kwargs["stock_list"]
            self.assertIn("999999.SH", codes)
            self.assertNotIn("000001.SH", codes)
            self.service.overview_stocks()
            clock.return_value = 29
            self.service.quotes(["600001.SH"], shared=True)
            self.sdk.refresh_cache.assert_called_once_with(market="AG", force=True)
            clock.return_value = 30
            self.service.overview_stocks()
            self.service.indices()
            self.assertEqual(self.sdk.refresh_cache.call_count, 2)
            clock.return_value = 38
            self.service.indices(force=True)
            self.service.overview_stocks(force=True)
            self.service.quotes(["600001.SH"], shared=True, force=True)
            self.assertEqual(self.sdk.refresh_cache.call_count, 3)
            clock.return_value = 66
            self.service.indices()
            self.assertEqual(self.sdk.refresh_cache.call_count, 3)
            clock.return_value = 68
            self.service.indices()
            self.assertEqual(self.sdk.refresh_cache.call_count, 4)

    def test_saved_chart_replays_same_day_samples_without_reviving_prices(self):
        from app.providers.tdx_local_quotes import LocalQuotes

        folder = Path(self.enterContext(TemporaryDirectory()))
        chart = LocalQuotes(folder, folder)
        symbol = "600001.SH"
        chart.record({symbol: 10.2}, self.now)
        chart.record({symbol: 10.3}, self.now + timedelta(seconds=30))
        chart.record({symbol: 10.4}, self.now + timedelta(minutes=1))
        later = self.now + timedelta(minutes=2)
        restored = LocalQuotes(folder, folder)
        restored.restore(later)
        self.assertEqual(restored.merge_line(symbol, None, later)[:4], [None, 10.3, 10.4, None])
        self.assertFalse(restored.quotes([symbol], include_intraday=True).prices)
        tomorrow = later + timedelta(days=1)
        other = LocalQuotes(folder, folder)
        other.restore(tomorrow)
        self.assertFalse(any(other.merge_line(symbol, None, tomorrow)))

    def test_minute_fallback_uses_last_real_sample_then_prefers_confirmed_bars(self):
        self.configured.return_value = False
        self.sdk.get_trading_calendar.return_value = ["20261230", "20261231"]
        self.sdk.get_market_data.return_value = {}
        symbol = "600001.SH"
        self.now = self.now.replace(minute=32, second=12)
        with patch("app.providers.tdx_sectors._load_client", return_value=self.sdk):
            first = self.service.quotes([symbol], shared=True, include_intraday=True)
            self.assertFalse(first.intraday)
            self.now += timedelta(seconds=30)
            self.sdk.get_market_snapshot_batch.side_effect = None
            self.sdk.get_market_snapshot_batch.return_value = {symbol: {"Now": 10.4, "LastClose": 10}}
            self.service.quotes([symbol], shared=True)
            self.now += timedelta(seconds=30)
            result = self.service.quotes([symbol], shared=True, include_intraday=True)
            self.assertEqual(result.intraday[symbol][:5], [None, None, None, 10.4, None])
            local = self.service._provider._local
            confirmed = [None] * 241
            confirmed[3] = 10.33
            self.assertEqual(local.merge_line(symbol, confirmed, self.now)[3], 10.33)
            self.assertFalse(any(local.merge_line(symbol, None, self.now + timedelta(days=1))))

    def test_auction_without_yesterday_or_client(self):
        self.now = self.now.replace(hour=9, minute=16)
        self.sdk.get_market_snapshot_batch.side_effect = lambda stock_list, field_list: {
            s: {"LastClose": 10, "Now": 0, "Buyp": [10.1], "Sellp": [10.1]}
            if s == "600001.SH" else {"LastClose": 10, "Now": 0} for s in stock_list
        }
        index = self.service.indices()
        self.assertTrue(index.auction)
        self.assertIsNone(index.indices[0].point)
        self.assertEqual(index.indices[0].change_pct, -0.47)
        quotes = self.service.quotes(["600001.SH", "880008.SH"], include_intraday=True, shared=True)
        self.assertEqual(quotes.quotes, {"600001.SH": 1, "880008.SH": -0.47})
        count = self.sdk.get_market_snapshot_batch.call_count
        self.service.quotes(["600001.SH"], include_intraday=True, shared=True)
        self.assertEqual(self.sdk.get_market_snapshot_batch.call_count, count)
        self.sdk.get_market_data.assert_not_called()

    def test_bad_or_missing_authorization_does_not_fall_back(self):
        self.sdk.get_trading_dates.return_value = []
        with self.assertRaises(SectorUnavailable):
            self.service.indices()
        self.sdk.get_trading_dates.side_effect = OSError("unavailable")
        with self.assertRaises(SectorUnavailable):
            self.service.overview_stocks()

    def test_delete_opens_a_temporary_client_only_after_confirmed_target(self):
        with self.assertRaises(ValueError):
            self.service.remove_stock("ZXG", "600001.SH", block_name="已改名")
        self.desktop.assert_not_called()
        client = Mock()
        client.get_user_sector.return_value = []
        before = [{"Code": s} for s in ("880008.SH", "399001.SZ", "600001.SH", "000001.SZ")]
        client.get_stock_list_in_sector.side_effect = [before, before[:-1]]
        with patch("app.providers.tdx_sectors._load_client", return_value=client):
            self.service.remove_stock("ZXG", "000001.SZ", block_name="自选股")
        client.del_user_block.assert_called_once()
        client.close.assert_called_once()
        self.server.assert_not_called()
