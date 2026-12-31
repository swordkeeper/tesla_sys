"""从通达信自行写出的分钟缓存生成带样本时间的报价。外层服务串行访问。"""

import json
from datetime import datetime, time, timedelta
from math import isfinite
from pathlib import Path

from app.providers.tdx_indices import _INDICES
from app.providers.tdx_local_files import read_auction, read_minutes, read_previous
from app.providers.tdx_quotes import _change, market_now
from app.schemas.sector import IndexQuote, IndexSnapshot, SectorQuotes


def _auction(now: datetime) -> bool:
    return now.weekday() < 5 and time(9, 15) <= now.time() < time(9, 30)


def _signature(root: Path):
    folder = root / "T0002" / "hq_cache"
    for market in ("sh", "sz", "bj"):
        for suffix in ("s.tnf", ".tfz"):
            try:
                stat = (folder / (market + suffix)).stat()
                yield stat.st_mtime_ns, stat.st_size
            except OSError:
                yield None


class LocalQuotes:
    def __init__(self, root: Path, data_dir: Path | None = None):
        self.root = root
        self.symbols = set(_INDICES)
        self._checked: datetime | None = None
        self._version = None
        self._lines = {}
        self._previous = {}
        self._prices = {}
        self._as_of = {}
        self._sample_day = None
        self._samples = {}
        self._sample_file = data_dir / "tdx_chart_samples.jsonl" if data_dir else None
        self._stored_day = None

    def restore(self, now: datetime):
        """启动时只重放当日已收到的快照，不将旧价格当作最新价。"""
        if not self._sample_file or self._stored_day is not None:
            return
        try:
            with self._sample_file.open("r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        text, prices = json.loads(line)
                        stamp = datetime.fromisoformat(text).astimezone(now.tzinfo)
                        if stamp.date() != now.date() or stamp > now or not isinstance(prices, dict):
                            continue
                        valid = {s: p for s, p in prices.items()
                                 if type(p) in (int, float) and isfinite(p) and p > 0}
                        self.record(valid, stamp, save=False)
                        self._stored_day = now.date()
                    except (TypeError, ValueError, OverflowError):
                        continue
        except (OSError, UnicodeError):
            pass

    def set_members(self, symbols: set[str]) -> None:
        self.symbols = symbols.union(_INDICES)

    def record(self, prices: dict[str, float], stamp: datetime, *, save=True) -> None:
        """保存该交易分钟实际收到的最后一笔快照。只作图，不参与涨跌幅或限价判断。"""
        if self._sample_day and stamp.date() < self._sample_day:
            return
        if self._sample_day != stamp.date():
            self._sample_day = stamp.date()
            self._samples.clear()
        minute = stamp.hour * 60 + stamp.minute
        if 570 <= minute < 690:
            slot = minute - 569
        elif 780 <= minute < 900:
            slot = minute - 659
        else:
            return
        received = {}
        for symbol, price in prices.items():
            if symbol.endswith((".SH", ".SZ", ".BJ")):
                series = self._samples.setdefault(symbol, {})
                if slot not in series or stamp > series[slot][0]:
                    series[slot] = (stamp, price)
                    received[symbol] = price
        if save and self._sample_file and received:
            try:
                self._sample_file.parent.mkdir(parents=True, exist_ok=True)
                mode = "a" if self._stored_day == stamp.date() else "w"
                with self._sample_file.open(mode, encoding="utf-8") as stream:
                    stream.write(json.dumps([stamp.isoformat(), received], separators=(",", ":")) + "\n")
                self._stored_day = stamp.date()
            except OSError:
                pass  # 磁盘不可写时仍保留本次进程内的分时和报价。

    def merge_line(self, symbol: str, line: list | None, now: datetime) -> list:
        """优先用已核实的分时，其次为同日文件，最后为已结束分钟的实收样本。"""
        self._refresh([symbol], now)
        result = list(line) if line else [None] * 241
        if local := self._lines.get(symbol):
            for slot, price in enumerate(local):
                if result[slot] is None:
                    result[slot] = price
        if self._sample_day == now.date():
            minute = now.replace(second=0, microsecond=0)
            for slot, (stamp, price) in self._samples.get(symbol, {}).items():
                if stamp < minute and result[slot] is None:
                    result[slot] = price
        return result

    def _refresh(self, symbols: list[str], now: datetime):
        # 总览、板块多批次和多个浏览器标签页共用一次文件检查。
        last = self._checked
        if (last and last.date() == now.date() and last.minute == now.minute
                and 0 <= (now - last).total_seconds() < 1
                and self.symbols.issuperset(symbols)):
            return
        self.symbols.update(symbols)
        # 每分钟重验日期和昨收，其余时刻仅在文件或成分变化时读取文件正文。
        version = (now.replace(second=0, microsecond=0), frozenset(self.symbols), tuple(_signature(self.root)))
        if _auction(now):
            # 竞价文件有逐笔时间，只使用当日最后一条有效参考价，不加入开盘后分时。
            samples = read_auction(self.root, list(self.symbols), now)
            self._lines = {}
            self._prices = {s: row[0] for s, row in samples.items()}
            self._as_of = {s: row[1] for s, row in samples.items()}
            self._previous = read_previous(self.root, list(samples), now)
            self._version = None
        elif self._version != version or (last and last > now):
            lines = read_minutes(self.root, list(self.symbols), now)
            previous = read_previous(self.root, list(lines), now)
            opening = now.replace(hour=9, minute=30, second=0, microsecond=0)
            prices, as_of = {}, {}
            for symbol, line in lines.items():
                slot = next(i for i in range(240, 0, -1) if line[i] is not None)
                prices[symbol] = line[slot]
                as_of[symbol] = opening + timedelta(minutes=slot + (90 if slot > 120 else 0))
            self._lines, self._previous = lines, previous
            self._prices, self._as_of = prices, as_of
            self._version = version
        self._checked = now

    def quotes(self, symbols: list[str], *, include_intraday: bool) -> SectorQuotes:
        now = market_now()
        self._refresh(symbols, now)
        prices = {s: self._prices[s] for s in symbols if s in self._prices}
        previous = {s: self._previous[s] for s in prices if s in self._previous}
        return SectorQuotes(
            local_cache=True, updated_at=now, live=False,
            auction=_auction(now),
            as_of={s: self._as_of[s] for s in prices}, prices=prices, previous=previous,
            quotes={s: pct for s in previous if (pct := _change(prices[s], previous[s])) is not None},
            intraday={s: self._lines[s] for s in prices if s in self._lines} if include_intraday else {},
        )

    def indices(self) -> IndexSnapshot:
        result = self.quotes(list(_INDICES), include_intraday=True)
        return IndexSnapshot(
            local_cache=True, updated_at=result.updated_at, live=False, auction=result.auction,
            next_refresh_in=None, trade_date=result.updated_at.date().isoformat() if result.prices else None,
            as_of=result.as_of,
            indices=[
                IndexQuote(symbol=s, name=name, point=result.prices.get(s),
                           previous=result.previous.get(s), change_pct=result.quotes.get(s),
                           open=None, high=None, low=None, prices=result.intraday.get(s, [None] * 241))
                for s, name in _INDICES.items()
            ],
        )
