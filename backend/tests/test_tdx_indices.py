"""使用内存中的 TQ 替身测试指数点位、交易日切换和分时缓存。"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pandas as pd

from app.providers.tdx_indices import IndexReader


SYMBOLS = ["880008.SH", "000001.SH", "399001.SZ", "399006.SZ", "000688.SH"]


class IndexReaderTest(unittest.TestCase):
    def setUp(self):
        self.reader = IndexReader()
        self.client = Mock()
        self.client.get_trading_calendar.return_value = ["20261228", "20261229", "20261230", "20261231"]
        self.client.get_more_info_batch.return_value = {s: {"HqDate": 20261230} for s in SYMBOLS}
        self.snapshots = {s: {"Now": "101.25", "LastClose": "100", "Open": 99, "Max": 105,
                              "Min": 95} for s in SYMBOLS}
        self.client.get_market_snapshot_batch.return_value = self.snapshots
        self.daily = {
            key: pd.DataFrame({s: values for s in SYMBOLS},
                              index=pd.to_datetime(["2026-12-28", "2026-12-29", "2026-12-30"]))
            for key, values in {"Open": [89, 95, 99], "Close": [90, 100, 102],
                                "High": [93, 104, 105], "Low": [87, 92, 95]}.items()
        }
        times = pd.to_datetime(["2026-12-29 09:31", "2026-12-29 15:00", "2026-12-30 09:31",
                                "2026-12-30 11:30", "2026-12-30 12:30", "2026-12-30 13:01",
                                "2026-12-30 15:00"])
        self.minute = {
            key: pd.DataFrame({s: values for s in SYMBOLS}, index=times)
            for key, values in {"Open": [95, 98, 99, 99, 999, 101, 103],
                                "Close": [96, 100, 101, 101.2, 999, 102.5, 102]}.items()
        }
        self.client.get_market_data.side_effect = lambda **kw: self.daily if kw["period"] == "1d" else self.minute

    def read(self, at, day="2026-12-30"):
        now = datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=timezone(timedelta(hours=8)))
        with patch("app.providers.tdx_indices.market_now", return_value=now):
            return self.reader.read(self.client)

    def test_preopen_uses_last_closed_day_and_previous_day(self):
        result = self.read("08:50")
        self.assertEqual(result.trade_date, "2026-12-29")
        self.assertFalse(result.live)
        self.assertEqual(result.next_refresh_in, 1500)
        self.assertEqual([q.symbol for q in result.indices], SYMBOLS)
        self.assertEqual([q.name for q in result.indices], ["全A等权", "上证指数", "深证成指", "创业板指", "科创50"])
        for q in result.indices:
            self.assertEqual((q.point, q.previous, q.change_pct), (100, 90, 11.11))
            self.assertEqual((q.open, q.high, q.low), (95, 104, 92))
            self.assertEqual(len(q.prices), 241)
            self.assertEqual((q.prices[0], q.prices[1], q.prices[-1]), (95, 96, 100))
            self.assertIsNone(q.prices[120])
        self.assertEqual(self.read("08:51").next_refresh_in, 1440)
        self.assertEqual(self.client.get_market_data.call_count, 2)
        for call in self.client.get_market_data.call_args_list:
            self.assertEqual(call.kwargs["end_time"], "20261229235959")
            self.assertEqual(call.kwargs["stock_list"], SYMBOLS)
            self.assertFalse(call.kwargs["fill_data"])
        self.client.get_market_snapshot_batch.assert_not_called()

    def test_weekend_uses_latest_confirmed_trading_day(self):
        self.client.get_trading_calendar.return_value = ["20261229", "20261230", "20270104"]
        weekend = self.read("10:00", "2027-01-02")
        self.assertFalse(weekend.live)
        self.assertEqual(weekend.trade_date, "2026-12-30")
        self.assertEqual(weekend.indices[0].previous, 100)
        self.assertEqual(weekend.indices[0].point, 102)
        self.assertEqual(weekend.indices[0].prices[-1], 102)
        self.client.get_market_snapshot_batch.assert_not_called()

    def test_auction_waits_for_todays_verified_quotes_without_yesterdays_chart(self):
        self.assertEqual(self.read("09:14:59").next_refresh_in, 1)
        self.client.get_market_data.reset_mock()
        dates = self.client.get_more_info_batch.return_value
        dates.update({s: {"HqDate": "20261229"} for s in SYMBOLS})
        pending = self.read("09:15")
        self.assertEqual(pending.trade_date, "2026-12-30")
        self.assertTrue(pending.live and pending.auction)
        self.assertIsNone(pending.next_refresh_in)
        self.assertTrue(all(q.point is None and q.prices == [None] * 241 for q in pending.indices))
        self.client.get_market_snapshot_batch.assert_not_called()
        self.client.get_pricevol.assert_not_called()
        self.read("09:15:00.500")
        self.client.get_more_info_batch.assert_called_once()
        dates[SYMBOLS[0]] = {"HqDate": 20261230}
        partial = self.read("09:15:01.500")
        self.assertEqual([q.point for q in partial.indices], [101.25, None, None, None, None])
        self.assertTrue(all(q.prices == [None] * 241 for q in partial.indices))
        self.assertEqual(self.client.get_market_snapshot_batch.call_args.kwargs["stock_list"], SYMBOLS[:1])
        dates.update({s: {"HqDate": "20261230"} for s in SYMBOLS})
        self.assertTrue(self.read("09:29:59.500").auction)
        self.assertEqual(self.client.get_more_info_batch.call_args.kwargs["stock_list"], SYMBOLS[1:])
        opened = self.read("09:30")
        self.assertTrue(opened.live)
        self.assertFalse(opened.auction)
        self.assertEqual(opened.indices[0].prices, [99] + [None] * 240)
        self.client.get_market_data.assert_not_called()
        self.client.get_pricevol.assert_not_called()

    def test_auction_hides_previous_close_placeholder_but_keeps_changed_reference(self):
        for row in self.snapshots.values():
            row.update(Now="100.00", Open=0, Max="0.00", Min=0)
        self.snapshots["000001.SH"]["Now"] = 99.6
        self.snapshots["399001.SZ"]["Open"] = 100
        result = self.read("09:19").indices
        self.assertEqual((result[4].point, result[4].change_pct), (None, None))
        self.assertEqual((result[1].point, result[1].change_pct), (99.6, -0.4))
        self.assertEqual((result[2].point, result[2].change_pct), (100, 0))
        self.assertTrue(all(q.prices == [None] * 241 for q in result))

    def test_open_rechecks_missing_dates_even_within_one_second_of_auction(self):
        self.client.get_more_info_batch.return_value = {}
        self.assertTrue(self.read("09:29:59.800").auction)
        self.client.get_more_info_batch.return_value = {s: {"HqDate": 20261230} for s in SYMBOLS}
        opened = self.read("09:30")
        self.assertFalse(opened.auction)
        self.assertEqual(opened.indices[0].point, 101.25)
        self.assertEqual(self.client.get_more_info_batch.call_count, 2)

    def test_auction_equally_weighted_native_change_does_not_invent_a_point(self):
        symbol = "880008.SH"
        self.snapshots[symbol].update(Now="0.00", Open=0, Max=0, Min=0)
        row = {"Now": "0.00", "Zaf": "-0.29"}
        self.client.get_pricevol.return_value = {symbol: row}
        for second, value, change in ((0, "-0.29", -0.29), (2, "0.00", 0), (4, "nan", None),
                                      (6, "inf", None), (8, None, None)):
            row["Zaf"] = value
            quote = self.read(f"09:20:{second:02}").indices[0]
            self.assertEqual(quote.change_pct, change)
            self.assertIsNone(quote.point)
            self.assertEqual(quote.prices, [None] * 241)
        self.client.get_pricevol.assert_called_with(stock_list=[symbol])
        self.assertEqual(self.client.get_pricevol.call_count, 5)
        self.snapshots[symbol]["Now"] = 102
        self.assertEqual(self.read("09:20:10").indices[0].change_pct, 2)
        self.snapshots[symbol]["Now"] = 0
        self.assertIsNone(self.read("09:30").indices[0].change_pct)
        self.assertEqual(self.client.get_pricevol.call_count, 5)

    def test_only_current_snapshots_change_within_minute(self):
        first = self.read("09:31:30")
        self.assertTrue(first.live)
        self.assertIsNone(first.next_refresh_in)
        self.assertEqual(first.indices[0].prices[:3], [99, 101, None])
        self.assertEqual((first.indices[0].point, first.indices[0].change_pct), (101.25, 1.25))
        self.snapshots[SYMBOLS[0]]["Now"] = "102"
        self.assertEqual(self.read("09:31:30.500").indices[0].point, 101.25)
        next_read = self.read("09:31:57")
        self.assertEqual(next_read.indices[0].point, 102)
        self.assertEqual(next_read.indices[0].prices, first.indices[0].prices)
        self.assertTrue(all(p is None for p in next_read.indices[0].prices[2:]))
        self.client.get_market_data.assert_called_once()
        self.assertEqual(self.client.get_market_snapshot_batch.call_count, 2)
        self.assertEqual(self.client.get_market_snapshot_batch.call_args.kwargs["stock_list"], SYMBOLS)
        self.read("09:32:01")
        self.assertEqual(self.client.get_market_data.call_count, 2)
        self.client.get_more_info_batch.assert_called_once()
        self.client.get_trading_calendar.assert_called_once()

    def test_delayed_minute_retries_only_until_the_new_bar_arrives(self):
        late = SYMBOLS[0]
        close = self.minute["Close"]
        close.loc["2026-12-30 09:31", late] = float("nan")
        initial = self.read("09:31")
        self.assertEqual(initial.indices[0].prices[:3], [99, None, None])
        self.assertEqual(initial.indices[1].prices[:3], [99, 101, None])
        self.read("09:31:01.500")
        self.client.get_market_data.assert_called_once()
        # 第二次响应仅返回迟到的标的，其他已读价仍然有效。
        close.loc["2026-12-30 09:31", late] = 101.1
        self.minute["Close"] = close[[late]]
        filled = self.read("09:31:03")
        self.assertEqual(filled.indices[0].prices[:3], [99, 101.1, None])
        self.assertEqual(filled.indices[1].prices[:3], [99, 101, None])
        self.assertIsNone(initial.indices[0].prices[1])
        self.read("09:31:16")
        self.assertEqual(self.client.get_market_data.call_count, 2)

    def test_unavailable_bars_keep_real_open_and_points_with_only_two_retries(self):
        self.minute = {}
        self.snapshots[SYMBOLS[0]]["Open"] = 0
        for at in ("09:30", "09:30:59", "09:31", "09:31:02", "09:31:03", "09:31:05",
                   "09:31:14", "09:31:15", "09:31:17", "09:31:59"):
            snapshot = self.read(at)
            self.assertEqual(snapshot.indices[0].point, 101.25)
            self.assertEqual(snapshot.indices[0].prices, [None] * 241)
            self.assertEqual(snapshot.indices[1].prices, [99] + [None] * 240)
        self.assertEqual(self.client.get_market_data.call_count, 3)

    def test_lunch_and_close_wake_for_delayed_last_bar_then_sleep(self):
        for at, slot, expected in (("11:30", 120, 101.2), ("15:00", 240, 102)):
            with self.subTest(at=at):
                stamp = f"2026-12-30 {at}"
                self.client.get_market_data.reset_mock()
                close = self.minute["Close"]
                close.loc[stamp, :] = float("nan")
                first = self.read(at)
                self.assertFalse(first.live)
                self.assertEqual(first.next_refresh_in, 3)
                self.assertIsNone(first.indices[0].prices[slot])
                self.assertEqual(self.read(f"{at}:02").next_refresh_in, 1)
                self.assertEqual(self.read(f"{at}:03").next_refresh_in, 12)
                close.loc[stamp, :] = expected
                final = self.read(f"{at}:15")
                self.assertEqual(final.indices[0].prices[slot], expected)
                self.assertGreater(final.next_refresh_in, 3600)
                self.read(f"{at}:30")
                calls = self.client.get_market_data.call_args_list
                self.assertEqual(sum(call.kwargs["period"] == "1m" for call in calls), 3)

    def test_late_arrival_can_leave_a_true_hole_without_erasing_older_bars(self):
        self.read("09:31")
        self.minute = {}
        self.assertEqual(self.read("09:32").indices[0].prices[:4], [99, 101, None, None])
        self.minute = {"Close": pd.DataFrame({s: [103] for s in SYMBOLS},
                                              index=pd.to_datetime(["2026-12-30 09:33"]))}
        self.assertEqual(self.read("09:33").indices[0].prices[:5], [99, 101, None, 103, None])

    def test_lunch_break_reuses_morning_and_resumes_at_open(self):
        lunch = self.read("11:30")
        self.assertFalse(lunch.live)
        self.assertEqual(lunch.next_refresh_in, 5400)
        self.assertEqual(lunch.indices[0].prices[120:122], [101.2, None])
        self.assertEqual(self.read("11:31").next_refresh_in, 5340)
        self.client.get_market_snapshot_batch.assert_called_once()
        self.read("12:59:59")
        self.assertTrue(self.read("13:00").live)
        self.assertEqual(self.read("13:01").indices[0].prices[120:123], [101.2, 102.5, None])
        self.client.get_more_info_batch.assert_called_once()

    def test_day_rollover_and_close_do_not_reuse_live_points(self):
        self.assertTrue(self.read("14:59:59.500").live)
        closed = self.read("15:00")
        self.assertFalse(closed.live)
        self.assertEqual(closed.trade_date, "2026-12-30")
        q = closed.indices[0]
        self.assertEqual((q.point, q.previous, q.change_pct, q.prices[240]), (102, 100, 2, 102))
        self.assertEqual(self.read("09:14:59", "2026-12-31").trade_date, closed.trade_date)
        self.client.get_more_info_batch.return_value = {s: {"HqDate": "20261231"} for s in SYMBOLS}
        opened = self.read("09:30", "2026-12-31")
        self.assertTrue(opened.live)
        self.assertEqual(opened.trade_date, "2026-12-31")
        self.assertEqual(opened.indices[0].prices, [99] + [None] * 240)
        self.assertEqual(self.client.get_more_info_batch.call_count, 2)

    def test_missing_and_stale_values_are_not_filled(self):
        a, b, c, d, e = SYMBOLS
        self.client.get_more_info_batch.return_value[a] = {"HqDate": "20261229"}
        self.snapshots[b]["LastClose"] = 0
        self.snapshots[c]["Now"] = "nan"
        del self.snapshots[d]
        self.minute = {}
        result = self.read("10:00")
        self.assertNotIn(a, self.client.get_market_snapshot_batch.call_args.kwargs["stock_list"])
        self.assertEqual([q.point for q in result.indices], [None, 101.25, None, None, 101.25])
        self.assertEqual([q.change_pct for q in result.indices], [None, None, None, None, 1.25])
        self.assertEqual(result.indices[-1].symbol, e)
        self.assertTrue(all(q.prices == [q.open] + [None] * 240 for q in result.indices))
        self.read("10:00:02")
        self.client.get_more_info_batch.assert_called_once()
        self.client.get_market_data.assert_called_once()
        self.client.get_more_info_batch.return_value[a] = {"HqDate": "20261230"}
        self.assertEqual(self.read("10:00:17").indices[0].point, 101.25)
        self.assertEqual(self.client.get_more_info_batch.call_args.kwargs["stock_list"], [a])

    def test_stale_daily_rows_and_missing_calendar_do_not_generate_quotes(self):
        self.daily["Close"] = self.daily["Close"].iloc[:-1]
        with self.assertRaises(RuntimeError):
            self.read("16:00")
        self.client.get_trading_calendar.return_value = []
        with self.assertRaises(RuntimeError):
            self.read("16:00", "2026-12-31")
        self.client.get_market_snapshot_batch.assert_not_called()

    def test_disconnected_client_never_returns_synthetic_points(self):
        self.client.get_market_snapshot_batch.return_value = {}
        with self.assertRaises(RuntimeError):
            self.read("10:00")
        self.client.get_market_snapshot_batch.side_effect = SystemExit(1)
        with self.assertRaises(RuntimeError):
            self.read("10:01")
        self.client.get_market_data.assert_not_called()
