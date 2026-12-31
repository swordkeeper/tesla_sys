"""构造临时通达信行情文件，不连接 TQ。"""

import os
import struct
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from app.providers.tdx_local_files import read_auction, read_minutes, read_previous


class LocalMarketFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.hq = self.root / "T0002" / "hq_cache"
        self.hq.mkdir(parents=True)
        self.now = datetime(2026, 12, 31, 10, 4, 25, tzinfo=timezone(timedelta(hours=8)))

    def cache(self, market, rows, written=None, trading_date=20261231):
        written = written or self.now
        index = self.hq / (market + "s.tnf")
        data = self.hq / (market + ".tfz")
        header = struct.pack("<42xI4x", trading_date)
        index.write_bytes(header + b"".join(code.encode().ljust(360, b"\0") for code in rows))
        raw = bytearray(5 * len(rows))
        for i, points in enumerate(rows.values()):
            if not points:
                continue
            struct.pack_into("<BI", raw, i * 5, 1, len(raw))
            for minute in (*range(570, 690), *range(780, 900)):
                raw.extend(struct.pack("<HffI12x", minute, points.get(minute, 0), 99, 100))
        data.write_bytes(raw)
        for path in (index, data):
            os.utime(path, (written.timestamp(), written.timestamp()))
        return data

    def day(self, symbol, rows):
        code, market = symbol.lower().split(".")
        folder = self.root / "vipdoc" / market / "lday"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (market + code + ".day")
        path.write_bytes(b"".join(struct.pack("<I12xi12x", date, close) for date, close in rows))
        return path

    def auction(self, name, written, records, date=20261231):
        folder = self.root / "T0002" / "zst_cache"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (name + ".auc2")
        path.write_bytes(struct.pack("<I", date) + b"".join(struct.pack("<HfiiBB", *row) for row in records))
        os.utime(path, (written.timestamp(), written.timestamp()))
        return path

    def test_first_slot_waits_for_minute_end_and_is_not_open(self):
        symbol = "600001.SH"
        opening = self.now.replace(hour=9, minute=30)
        self.cache("sh", {"600001": {570: 10}}, opening)
        self.assertEqual(read_minutes(self.root, [symbol], opening), {})
        self.assertEqual(read_minutes(self.root, [symbol], self.now), {})
        self.cache("sh", {"600001": {570: 10, 571: 10.5}}, opening + timedelta(minutes=1))
        line = read_minutes(self.root, [symbol], self.now)[symbol]
        self.assertEqual(line, [None, 10] + [None] * 239)

    def test_lunch_and_last_minute_keep_their_positions_without_filling_gaps(self):
        now = self.now.replace(hour=15, minute=0)
        self.cache("sz", {"000002": {570: 11, 571: float("nan"), 572: -1, 689: 12, 780: 13, 899: 14}}, now)
        line = read_minutes(self.root, ["000002.SZ"], now)["000002.SZ"]
        expected = [None] * 241
        expected[1], expected[120], expected[121], expected[240] = 11, 12, 13, 14
        self.assertEqual(line, expected)

    def test_lookup_follows_index_order_skips_empty_and_matches_shanghai_alias(self):
        self.cache("sh", {"600003": None, "999999": {570: 3500}, "000001": {570: 3498}})
        self.cache("sz", {"000001": {570: 10}})
        self.cache("bj", {"920001": {570: 11}})
        symbols = ["600003.SH", "000001.SH", "000001.SZ", "920001.BJ", "ABC.US", "../ABC.SH", "000001.SH"]
        result = read_minutes(self.root, symbols, self.now)
        self.assertEqual({s: row[1] for s, row in result.items()}, {
            "000001.SH": 3500, "000001.SZ": 10, "920001.BJ": 11,
        })

    def test_future_positive_slots_reject_the_affected_row_only(self):
        self.cache("sh", {"600001": {570: 10, 899: 11}, "600002": {570: 9}})
        rows = read_minutes(self.root, ["600001.SH", "600002.SH"], self.now)
        self.assertEqual(list(rows), ["600002.SH"])

    def test_index_header_rejects_previous_day_even_after_touching_files_today(self):
        self.cache("sh", {"600001": {570: 10}}, trading_date=20261230)
        self.assertEqual(read_minutes(self.root, ["600001.SH"], self.now), {})

    def test_minute_float_noise_is_rounded_at_the_market_precision(self):
        self.cache("sh", {"880008": {570: 1179.09}, "600001": {570: 12.31}, "510300": {570: 4.032}})
        rows = read_minutes(self.root, ["880008.SH", "600001.SH", "510300.SH"], self.now)
        self.assertEqual({s: line[1] for s, line in rows.items()}, {
            "880008.SH": 1179.09, "600001.SH": 12.31, "510300.SH": 4.032,
        })

    def test_reject_wrong_day_future_file_and_weekend(self):
        for stamp in (self.now - timedelta(days=1), self.now + timedelta(minutes=1), self.now + timedelta(days=2)):
            with self.subTest(stamp=stamp):
                self.cache("sh", {"600001": {570: 10}}, stamp)
                self.assertEqual(read_minutes(self.root, ["600001.SH"], self.now), {})
        self.assertEqual(read_minutes(self.root, ["600001.SH"], stamp), {})

    def test_bad_offset_and_truncation_never_read_another_symbol(self):
        data = self.cache("sh", {"600001": {570: 10}})
        raw = data.read_bytes()
        for broken in (raw[:1] + struct.pack("<I", 100000) + raw[5:], raw[:-1]):
            data.write_bytes(broken)
            os.utime(data, (self.now.timestamp(), self.now.timestamp()))
            self.assertEqual(read_minutes(self.root, ["600001.SH"], self.now), {})

    def test_previous_session_only_with_or_without_today_and_no_stale_fallback(self):
        self.day("999999.SH", [(20261230, 358357), (20261231, 358100)])
        self.day("000001.SZ", [(20261230, 1021)])
        self.day("600001.SH", [(20261229, 902)])
        self.day("600002.SH", [(20261231, 903)])
        self.day("600003.SH", [(20261230, 0)])
        self.day("600004.SH", [(20261230, 901)]).write_bytes(b"truncated")
        symbols = ["000001.SH", "000001.SZ", "600001.SH", "600002.SH", "600003.SH", "600004.SH", "000005.SZ"]
        self.assertEqual(read_previous(self.root, symbols, self.now), {"000001.SH": 3583.57, "000001.SZ": 10.21})

    def test_previous_friday_on_monday_ignores_older_halted_data(self):
        self.day("000001.SH", [(20261225, 355001)])
        self.day("920001.BJ", [(20261224, 1021)])
        symbols = ["000001.SH", "920001.BJ"]
        self.assertEqual(read_previous(self.root, symbols, self.now.replace(day=28)), {"000001.SH": 3550.01})

    def test_etf_previous_uses_thousandths_and_unknown_units_are_skipped(self):
        self.day("510300.SH", [(20261230, 4032)])
        self.day("159915.SZ", [(20261230, 2212)])
        self.day("110001.SH", [(20261230, 94123)])
        symbols = ["510300.SH", "159915.SZ", "110001.SH"]
        self.assertEqual(read_previous(self.root, symbols, self.now), {"510300.SH": 4.032, "159915.SZ": 2.212})

    def test_auction_returns_only_requested_prices_with_exact_record_time(self):
        now = self.now.replace(hour=9, minute=27)
        self.auction("sh600001", now, [(555, 11.03, 12, -9, 8, 3), (564, 11.13, 40, 20, 8, 57)])
        self.auction("sz159915", now, [(555, 2.213, 12, -9, 8, 0)])
        self.auction("sz000001", now, [(555, 10, 10, 20, 8, 0)])
        result = read_auction(self.root, ["600001.SH", "159915.SZ", "600003.SH"], now)
        self.assertEqual(result, {
            "600001.SH": (11.13, now.replace(minute=24, second=57)),
            "159915.SZ": (2.213, now.replace(minute=15, second=0)),
        })

    def test_auction_never_crosses_session_or_uses_wrong_date(self):
        symbol = "600001.SH"
        start = self.now.replace(hour=9, minute=15, second=0)
        row = [(555, 10, 1, 0, 8, 0)]
        self.auction("sh600001", start, row)
        self.assertEqual(read_auction(self.root, [symbol], start), {symbol: (10, start)})
        self.assertEqual(read_auction(self.root, [symbol], start - timedelta(seconds=1)), {})
        self.assertEqual(read_auction(self.root, [symbol], start.replace(minute=30)), {})
        self.auction("sh600001", start, row, date=20261230)
        self.assertEqual(read_auction(self.root, [symbol], start), {})
        self.auction("sh600001", start + timedelta(minutes=1), row)
        self.assertEqual(read_auction(self.root, [symbol], start), {})

    def test_auction_rejects_uncertain_prices_malformed_timestamps_and_truncation(self):
        now = self.now.replace(hour=9, minute=20)
        first = (555, 10, 1, 0, 8, 5)
        for record in (
            first, (555, 10, 1, 0, 8, 4), (556, 10, 1, 0, 8, 60), (561, 10, 1, 0, 8, 0),
            (556, 10, 0, 0, 8, 0), (556, 10, 1, 0, 7, 0), (556, 0, 1, 0, 8, 0),
            (556, float("nan"), 1, 0, 8, 0), (556, float("inf"), 1, 0, 8, 0),
        ):
            with self.subTest(record=record):
                self.auction("sh600001", now, [first, record])
                self.assertEqual(read_auction(self.root, ["600001.SH"], now), {})
        path = self.auction("sh600001", now, [first])
        path.write_bytes(path.read_bytes()[:-1])
        os.utime(path, (now.timestamp(), now.timestamp()))
        self.assertEqual(read_auction(self.root, ["600001.SH"], now), {})
