"""板块名单读文件，行情优先独立服务，未配置时复用通达信客户端会话。"""

import importlib.util
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep

from app.providers.tdx_board_files import read_local_sectors
from app.providers.tdx_indices import IndexReader, _INDICES
from app.providers.tdx_local_quotes import LocalQuotes
from app.providers.tdx_quotes import QuoteCache, market_now, read_quotes
from app.providers.tdx_sectors import SectorUnavailable, TdxSectorProvider
from app.schemas.sector import IndexSnapshot, Sector, SectorQuotes

_REFRESH_SECONDS = 30


class MarketPaused(SectorUnavailable):
    """缺少组件或行情授权时，网页暂停取价，仍可查看板块和标签。"""


def _configured(ini: Path) -> bool:
    # 仅判断是否已配置。凭据由官方组件自行读取，不写入项目、接口或日志。
    try:
        with ini.open("rb") as stream:
            for line in stream:
                key, _, value = line.partition(b"=")
                if key.strip().lower() == b"token":
                    return bool(value.strip().strip(b'"'))
    except OSError:
        return False
    return False


def _load_server(plugin: Path):
    source = plugin / "sys" / "tqserver.py"
    if not source.is_file() or not (plugin / "TdxAiData.dll").is_file():
        raise MarketPaused("独立行情组件缺失，请检查通达信 PYPlugins 目录。")
    spec = importlib.util.spec_from_file_location("tesla_tqserver", source)
    if not spec or not spec.loader:
        raise MarketPaused("无法加载通达信独立行情组件。")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.tqs


class _ServerQuotes:
    """将本机 tqserver 的批量接口转换为报价与指数读取器共用的字段。"""

    def __init__(self, tqs):
        self.tqs = tqs

    def get_trading_calendar(self, market, start, end):
        days = self.tqs.get_trading_dates(market, start, end)
        if not isinstance(days, list) or not days:
            raise MarketPaused("独立行情未返回交易日历，请检查数据服务授权和网络。")
        return [str(s).replace("-", "") for s in days]

    def get_market_data(self, **options):
        return self.tqs.get_market_data(**options)

    def _batch(self, fetch, stock_list, field_list):
        result = {}
        for offset in range(0, len(stock_list), 100):
            symbols = stock_list[offset:offset + 100]
            rows = fetch(stock_list=symbols, field_list=field_list)
            if isinstance(rows, dict):
                result.update((s, rows[s]) for s in symbols if isinstance(rows.get(s), dict) and rows[s])
        return result

    def get_market_snapshot_batch(self, stock_list, field_list):
        return self._batch(self.tqs.get_market_snapshot_batch, stock_list, field_list)

    def get_more_info_batch(self, stock_list, field_list):
        return self._batch(self.tqs.get_more_info_batch, stock_list, field_list)

    def get_pricevol(self, stock_list):
        # tqserver 1.3.4 不提供客户端的 get_pricevol。只查快照里的报价及扩展行情的涨幅。
        sectors = [s for s in stock_list if s.startswith("88") and s.endswith(".SH")]
        result = self.get_market_snapshot_batch(stock_list, ["Now", "LastClose"])
        if sectors:
            for symbol, row in self.get_more_info_batch(sectors, ["ZAF"]).items():
                result.setdefault(symbol, {})["Zaf"] = row.get("ZAF")
        return result


class _DesktopQuotes:
    """只暴露批量读取。桌面端不逐只重试，也不调用额外的 get_pricevol。"""

    def __init__(self, client):
        self._refresh = client.refresh_cache
        self._snapshots = client.get_market_snapshot_batch
        self.get_trading_calendar = client.get_trading_calendar
        self.get_market_data = client.get_market_data
        self._more = client.get_more_info_batch
        self._info = {}
        self._day = None
        self._due = 0
        self.members = set()
        self._started = self._finished = -float("inf")

    def refresh(self, force: bool) -> bool:
        # 屏幕外的股票可能一直停在旧快照。只有页面正请求盘中行情时更新，
        # 同一个按钮触发的多批个股、指数、总览共享一次全市场刷新。
        now = market_now()
        minute = now.hour * 60 + now.minute
        if now.weekday() >= 5 or not (555 <= minute < 690 or 780 <= minute < 900):
            return False
        stamp = monotonic()
        remaining = self._started + _REFRESH_SECONDS - stamp
        if force:
            if stamp - self._finished < 5:
                return False
        elif remaining > 0:
            if remaining > 0.25:
                return False
            sleep(remaining)  # 定时器提前少许到达时仍须等满 30 秒。
        self._started = monotonic()
        try:
            result = self._refresh(market="AG", force=True)
            if not result:
                raise SectorUnavailable("通达信未完成行情刷新。")
        finally:
            self._finished = monotonic()
        return True

    def get_market_snapshot_batch(self, stock_list, field_list):
        # 本机看盘软件按 999999 更新上证指数，000001 的镜像快照可能停在旧点位。
        alias = {"000001.SH": "999999.SH"}
        codes = list(dict.fromkeys(alias.get(s, s) for s in stock_list))
        rows = self._snapshots(stock_list=codes, field_list=field_list)
        if not isinstance(rows, dict):
            return {}
        return {s: rows[code] for s in stock_list if (code := alias.get(s, s)) in rows}

    def get_more_info_batch(self, stock_list, field_list):
        # 涨跌停价格在当日固定。将指数日期和所有板块的限价合在一次请求中，
        # 避免切换页面、股价脱离平盘、缺少某只的限价时各自触发增强行情刷新。
        now = market_now()
        day = now.strftime("%Y%m%d")
        if self._day != day:
            self._day, self._info, self._due = day, {}, 0

        def needed(symbol):
            row = self._info.get(symbol, {})
            return not row or (symbol not in _INDICES and not (row.get("ZTPrice") or row.get("DTPrice")))

        missing = [s for s in stock_list if needed(s)]
        if missing and monotonic() >= self._due:
            codes = list(dict.fromkeys([*_INDICES, *missing, *sorted(self.members)]))
            codes = [s for s in codes if needed(s)]
            self._due = monotonic() + (_REFRESH_SECONDS if (now.hour, now.minute) < (9, 30) else 60)
            rows = self._more(stock_list=codes, field_list=["HqDate", "ZTPrice", "DTPrice"])
            if isinstance(rows, dict):
                self._info.update((s, row) for s, row in rows.items()
                                  if isinstance(row, dict) and str(row.get("HqDate")) == day)
        return {s: self._info[s] for s in stock_list if s in self._info}


class IndependentProvider:
    def __init__(self, root: Path | None, *, data_dir: Path | None = None):
        self.root = root
        self._local = LocalQuotes(root, data_dir) if root is not None else None
        self._market = None
        self._desktop = TdxSectorProvider(root)
        self._feed = None
        self._retry_at = 0
        self._members = set()
        self._indices = IndexReader(_REFRESH_SECONDS)
        self._quotes = QuoteCache(_REFRESH_SECONDS)
        self._limits = {}

    def read(self, *, previous: list[Sector]) -> list[Sector]:
        sectors = read_local_sectors(self.root, previous)
        if self._local:
            self._local.set_members({m.symbol for board in sectors for m in board.members})
            self._members = {s for s in self._local.symbols if s.endswith((".SH", ".SZ", ".BJ"))}
        return sectors

    def close(self):
        self._desktop.close()
        self._feed = None

    def remove_stock(self, board: Sector, symbol: str) -> Sector:
        # 已打开的桌面会话由服务锁保护，不另开连接或中断行情。
        if self._feed is not None:
            return self._desktop.remove_stock(board, symbol)
        with closing(TdxSectorProvider(self.root)) as editor:
            return editor.remove_stock(board, symbol)

    def _server(self):
        if self.root is None:
            raise MarketPaused("请先配置本机通达信安装目录。")
        plugin = self.root / "PYPlugins"
        if not _configured(plugin / "TdxAiData.ini"):
            return None
        if self._market is None:
            self._market = _ServerQuotes(_load_server(plugin))
        return self._market

    @contextmanager
    def _live(self, force=False, domestic=True):
        server = self._server()
        if server is not None:
            yield server
            return
        if not force and monotonic() < self._retry_at:
            raise SectorUnavailable("通达信连接正在恢复。")
        try:
            with self._desktop._session() as client:
                if self._feed is None:
                    self._feed = _DesktopQuotes(client)
                    self._local.restore(market_now())
                self._retry_at = 0
                self._feed.members = self._members
                if domestic and self._feed.refresh(force):
                    self._quotes.prices.clear()
                    self._indices.invalidate_snapshot()
                yield self._feed
        except SectorUnavailable:
            self._feed = None
            self._retry_at = monotonic() + _REFRESH_SECONDS
            self._indices, self._quotes, self._limits = IndexReader(_REFRESH_SECONDS), QuoteCache(_REFRESH_SECONDS), {}
            raise

    def indices(self, *, force=False) -> IndexSnapshot:
        try:
            with self._live(force) as feed:
                try:
                    result = self._indices.read(feed, force=force)
                except RuntimeError:
                    # 个别时段指数尚未发布，不要因缺指数而重连、清空整个板块报价。
                    if feed is self._feed:
                        return self._local.indices()
                    raise
                if feed is self._feed and result.live and not result.auction:
                    self._local.record({q.symbol: q.point for q in result.indices if q.point}, result.updated_at)
                    for q in result.indices:
                        q.prices = self._local.merge_line(q.symbol, q.prices, result.updated_at)
                return result
        except SectorUnavailable:
            if self._local and monotonic() < self._retry_at:
                return self._local.indices()
            raise
        except (Exception, SystemExit) as exc:
            raise SectorUnavailable("通达信指数行情暂不可用。") from exc

    def quotes(self, symbols: list[str], *, include_speed=True, include_intraday=False, shared=False,
               force=False) -> SectorQuotes:
        try:
            with self._live(force, domestic=any(s.endswith((".SH", ".SZ", ".BJ")) for s in symbols)) as feed:
                # 桌面快照已含涨速，后台成分也用同一批量接口和同一轮缓存。
                result = read_quotes(feed, symbols, self._limits,
                                     speed_3m=include_speed or shared or feed is self._feed,
                                     include_intraday=include_intraday, shared=self._quotes if shared else None,
                                     force=force)
                if feed is self._feed and result.live and not result.auction and result.updated_at:
                    if shared:
                        # 来自不同标签页的同批报价可能在不同时间取得，不能统一回填到最早时刻。
                        groups = {}
                        for s, price in result.prices.items():
                            item = self._quotes.prices.get(s)
                            if item is not None:
                                groups.setdefault(item.at, {})[s] = price
                        for stamp, prices in groups.items():
                            self._local.record(prices, stamp)
                    else:
                        self._local.record(result.prices, result.updated_at)
                    if include_intraday or shared:
                        for symbol in result.prices:
                            if not symbol.endswith((".SH", ".SZ", ".BJ")):
                                continue
                            line = self._local.merge_line(symbol, result.intraday.get(symbol), result.updated_at)
                            if any(line):
                                result.intraday[symbol] = line
                if not include_speed:
                    result.speed_3m = {}
                return result
        except SectorUnavailable:
            if self._local and monotonic() < self._retry_at:
                return self._local.quotes(symbols, include_intraday=include_intraday)
            raise
        except (Exception, SystemExit) as exc:
            raise SectorUnavailable("通达信个股行情暂不可用。") from exc
