# 数据源与外部资源登记

## 同花顺 Level2 主力大单（大红球圆圈数据）

| 项 | 内容 |
| --- | --- |
| 名称 | 同花顺 Level2 `mainMonitorDetail` 主力大单 |
| 接口 | `https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode=六位代码` |
| 请求要求 | GET；`Referer: http://stockpage.10jqka.com.cn/`；普通 User-Agent；返回 gzip 压缩 JSON |
| 用途 | 「大红球」页面分时图上的红绿大单圆圈（`tradetype` 1 买 / 2 卖，`money` 单位元） |
| 接入位置 | `backend/app/services/bigorder_service.py`、`backend/app/services/intraday_service.py` |
| 刷新方式 | 大红球页可见时约每 3 秒获取当前股票的大单，后端按股票缓存 2.8 秒，失败后退避 30 秒。大单请求与通达信分时分开，分时仅在首次载入、换股或手动刷新时查询 |
| 状态 | 已接入（2026-12-16） |

## 变更记录

| 日期 | 变更 |
| --- | --- |
| 2026-12-16 | 登记并接入同花顺 Level2 主力大单接口，用于大红球页面的红绿大单圆圈 |

> 记录本项目**调用的数据源、下载的外部资源、参考链接**（含未接入的候选）。
> 规则：每发现/新增一个数据源或外部资源，必须登记：名称、链接、许可、获取方式、用途、状态、接入位置。
> **密钥/Token 一律不写在本文件**，只记录其在环境变量中的名称（如 `TESLA_TUSHARE_TOKEN`）。
> 最后更新：2026-12-31

---

## 1. 项目使用的数据源

| 名称 | 类型 | 链接 | 许可 | 获取方式 | 用途 | 状态 | 接入位置 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock（内置） | 占位数据 | 无 | 项目自有 | 本地生成，固定种子 | 保留 `/api/v1/stocks` 及单股查询接口的兼容性 | **仅旧接口使用** | [backend/app/providers/mock.py](../backend/app/providers/mock.py) |
| 通达信自选股和自定义板块 | 本机文件 | [读取方式](realtime-sectors.md#排序置顶与锁定) | 用户已有商业客户端，遵循其许可 | 只读 `TESLA_TDX_DIR` 下的 `T0002/blocknew/blocknew.cfg`、`ZXG.blk` 和目录中各板块对应的 `.blk`，按文件顺序解析跨市场成员 | 板块目录、成员和总览个股范围 | **已启用，无需数据服务 Key** | [tdx_board_files.py](../backend/app/providers/tdx_board_files.py) |
| 通达信本机股票名称 | 本机文件 | [配置示例](../backend/.env.example) | 同上 | 优先复用上次板块快照，再按需只读 `T0002/hq_cache` 下的 `shs.tnf`、`szs.tnf`、`bjs.tnf` 和 `tdxmgag.cfg` | 补齐沪深北及部分美股的名称 | **已启用** | [tdx_board_files.py](../backend/app/providers/tdx_board_files.py) |
| 通达信 TQ 删除板块成员 | 本机写入接口 | [删除操作说明](realtime-sectors.md#从本板块删除股票) | 用户已有商业客户端，遵循其许可 | 通过 `TESLA_TDX_DIR` 下的 TQ 调用 `del_user_block`，指定板块代码、单只股票及 `show=False` | 用户二次确认后从指定板块移除一只股票，随后读回核对 | **已启用，仅实时板块** | [板块接口](../backend/app/api/v1/endpoints/sectors.py)、[通达信适配器](../backend/app/providers/tdx_sectors.py) |
| 通达信 TQ 添加板块成员 | 本机写入接口 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可 | 本机 `PYPlugins/sys/tqcenter.py` 提供 `send_user_block` | 仅用于实测时向指定板块添加测试成员。接口不能指定插入位置 | **仅限实测辅助** | 本机 TQ SDK，未接入应用界面或业务接口 |
| 通达信桌面 TQ 行情 | 官方客户端 SDK | [官方缓存刷新说明](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10f9145us1g.html) | 遵循本机通达信许可及行情权限，需登录客户端 | 通过 `TESLA_TDX_DIR` 下的 `PYPlugins/sys/tqcenter.py` 连接本机通达信，用 `get_market_snapshot_batch` 读取报价和原生涨速，`get_more_info_batch` 合并查指数日期及当日涨跌停价，`get_trading_calendar` 与 `get_market_data` 查交易日历和 K 线 | 总览指数、个股和实时板块的行情与分时 | **未配置独立服务授权时使用** | [行情适配器](../backend/app/providers/tdx_independent.py)、[客户端适配器](../backend/app/providers/tdx_sectors.py)、[指数](../backend/app/providers/tdx_indices.py)、[个股](../backend/app/providers/tdx_quotes.py) |
| 通达信 A 股行情缓存刷新 | 官方客户端 SDK | [refresh_cache](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10f9145us1g.html) | 依本机通达信许可及行情权限使用，需登录客户端 | 沪深北竞价和盘中有页面请求时，按需调用 `refresh_cache(market="AG", force=True)` | 更新客户端缓存后批量取价，减少读取旧快照的情况 | **已启用，客户端每轮都可能显示进度条** | [桌面行情适配器](../backend/app/providers/tdx_independent.py) |
| 通达信本机分钟行情 | 本机文件 | [缓存说明](realtime-sectors.md#本机行情缓存) | 遵循本机通达信许可及数据使用权限 | 只读 `T0002/hq_cache` 下的 `shs.tnf`、`szs.tnf`、`bjs.tnf` 及对应 `sh.tfz`、`sz.tfz`、`bj.tfz`，核对代码、文件日期和完整交易分钟 | 缓存价格、样本时间及当日分时，部分沪深北股票、指数及 ETF | **盘中补充分时图，也在桌面会话异常时使用，非实时** | [文件读取](../backend/app/providers/tdx_local_files.py)、[报价组装](../backend/app/providers/tdx_local_quotes.py) |
| 桌面行情分时采样 | 项目本机文件和内存 | [采样说明](realtime-sectors.md#行情与时间) | 沿用通达信客户端行情使用权限 | 项目数据目录下的 `tdx_chart_samples.jsonl` 记录当日实收的沪深北报价和接收时间，当天重启后恢复，换日写入新样本时清理旧文件 | SDK 与同日本机分钟线都缺失时，用各已结束分钟最后实收的报价补图，不作为官方分钟收盘价或涨跌停依据 | **已启用，仅用于分时图** | [采样与合并](../backend/app/providers/tdx_local_quotes.py)、[行情适配器](../backend/app/providers/tdx_independent.py) |
| 通达信本机竞价参考 | 本机文件 | [缓存说明](realtime-sectors.md#本机行情缓存) | 同上 | 09:15 至 09:30 前只读 `T0002/zst_cache/*.auc2`，核验文件内日期和每条样本时刻 | 仅作当日竞价参考，不代替成交价，开盘后不沿用 | **桌面会话异常时使用，部分覆盖** | [tdx_local_files.py](../backend/app/providers/tdx_local_files.py) |
| 通达信本机日线 | 本机文件 | [缓存说明](realtime-sectors.md#本机行情缓存) | 同上 | 只读 `vipdoc/<市场>/lday/*.day` 尾部记录，核对日期和价格单位 | 用前一工作日收盘价计算涨跌幅，缺少对应日线时留空 | **桌面会话异常时使用** | [tdx_local_files.py](../backend/app/providers/tdx_local_files.py) |
| 通达信独立数据服务 | 官方 SDK 与独立行情后台 | [通达信官方说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1hjbgqpdhv114.html) | 遵循通达信许可及数据服务授权，需 Key | 使用安装目录自带的 `PYPlugins/sys/tqserver.py` 和 `PYPlugins/TdxAiData.dll`，由组件读取 `PYPlugins/TdxAiData.ini` 的 `token` | 总览与实时板块的独立行情源 | **配置 Key 后使用** | [tdx_independent.py](../backend/app/providers/tdx_independent.py) |
| 独立服务交易日历、指数及分时 | 行情接口 | [指数接口](http://127.0.0.1:8000/api/v1/indices) | 同上 | 调用 `get_trading_dates`、`get_market_snapshot_batch`、`get_more_info_batch` 和 `get_market_data`，按日期核对日线与分钟线 | 五个指数的点位、涨跌幅和分时回放 | **待授权验证** | [tdx_indices.py](../backend/app/providers/tdx_indices.py) |
| 独立服务个股报价及涨跌停价 | 行情接口 | [个股样本接口](http://127.0.0.1:8000/api/v1/indices/stocks) | 同上 | 批量快照取 `Now`、`LastClose` 和展示股的 `Zangsu`，扩展行情取 `HqDate`、`ZTPrice` 和 `DTPrice`。单板按需读取 1 分钟线 | 实时板块、总览个股、市场情绪和涨跌排行 | **待授权验证** | [tdx_quotes.py](../backend/app/providers/tdx_quotes.py)、[板块服务](../backend/app/services/sector_service.py) |
| 独立服务集合竞价快照 | 行情接口 | [行情与时间](realtime-sectors.md#行情与时间) | 同上 | 交易日 09:15 至 09:30 读取个股 `Buyp`、`Sellp`、`Now`、`Open` 和 `LastClose`。全A等权尚无点位时可从扩展行情读取 `ZAF` | 展示已发布点位和竞价涨跌幅，按页面实际收到的真实涨跌幅采样绘图 | **待授权验证** | [指数](../backend/app/providers/tdx_indices.py)、[个股](../backend/app/providers/tdx_quotes.py) |
| 板块内容和显示顺序 | 项目本机文件 | [快照与排序文件的保存位置](realtime-sectors.md#排序置顶与锁定) | 限本机使用 | 成功读取后保存内容，另存顺序、置顶和锁定状态 | 离线查看和持久化排序，不写回通达信 | **已启用** | [sector_service.py](../backend/app/services/sector_service.py) |
| 股票标签 | 项目本机文件 | [标签说明](realtime-sectors.md#给股票打标签) | 限本机使用 | Python 标准库 `sqlite3` 读写数据目录下的 `sector_tags.sqlite3` | 按完整股票代码跨板块共享用户输入的标签，不写回通达信 | **已启用** | [sector_tags.py](../backend/app/services/sector_tags.py) |
| fupan_sys 本地历史数据 | 本地文件迁移 | `E:\fupan_sys`（不在本仓库内） | 项目自有 | 一次性脚本读取 `问题记录/问题清单.md`、`每日陈述/YYYY/MM/YYYY-MM-DD.md` 导入 | 复盘记录的历史问题与每日陈述 | **已迁移**（导入后不再依赖源目录） | `<data_dir>/fupan/`（`TESLA_DATA_DIR`） |
| 通达信 TQ（TQ 数据接口） | 本机行情终端 | 本机 `D:\tdx`（`TdxW.exe`，配置项 `TESLA_TDX_HOME`） | 商业客户端（用户本机已有） | 本机 Python 加载 `<TESLA_TDX_HOME>\PYPlugins\user\tqcenter.py`，`tq.initialize(<真实 py 路径>)` 连接运行中的客户端 | **本地库行情数据源**：A 股各级别 K 线（1m/5m/30m/1d/1w/1mon）+ 分时（1m 还原） | **已启用** | [backend/app/providers/tdx_tq.py](../backend/app/providers/tdx_tq.py) |

行情总览的指数依次为全A等权（`880008.SH`）、上证指数（`000001.SH`）、深证成指（`399001.SZ`）、创业板指（`399006.SZ`）和科创50（`000688.SH`）。本机 `000001.SH` 的快照可能停在旧点位，桌面端采用 `999999.SH` 读取上证指数快照，对外仍返回 `000001.SH`。缺失数据不以模拟值补齐。总览的市场情绪、个股和排行只反映自选股及自定义板块内去重且有有效报价的沪深北 A 股，不代表全市场。`TESLA_DATA_PROVIDER`（默认 `mock`）只控制旧接口 `/api/v1/stocks` 及其单股查询。

**桌面会话异常后 30 秒内使用本机缓存。** 手动刷新可提前重连。等待重试期间，数据的实际时刻以各标的的有效样本为准。文件可能长时间不变，缺失的证券、分钟、竞价或昨收不向客户端补查。2026-12-31 检查时本机共有 23 个 `.auc2` 文件，其中最早观察到的写入时间为 09:31，无法保证竞价时段已有可读样本。文件解析基于本机格式核验，通达信版本或缓存结构改变后须重新验证。

**配置 Key 后使用独立服务。** `D:\tdx\PYPlugins\TdxAiData.ini` 的 `[Token]` 节设置 `token` 后，行情总览与实时板块共用独立服务的报价缓存。响应速度、字段和市场覆盖待本机授权后验证。港美市场按当地工作日和常规时段安排更新，未接入独立的境外节假日日历。独立服务取价不调用看盘客户端行情接口。

**刷新方式。** 前端和后端共同控制刷新频率。页面可见时每 30 秒自动更新一次，隐藏时暂停。手动刷新时，[指数和个股接口](architecture.md#5-接口约定v1)通过查询参数 `force=true` 请求即时更新，板块报价通过 JSON 请求体的 `force` 字段请求即时更新。

**桌面 TQ 的刷新风险。** 未配置独立服务授权时，项目共用一条桌面 TQ 连接。按[通达信官方说明](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10f9145us1g.html)，`refresh_cache` 会显示客户端加载界面。项目只在沪深北竞价和盘中有页面请求时更新 A 股行情缓存。各批共用一次更新，两次自动更新的开始时间至少相隔 30 秒。手动刷新可提前执行，距上次更新完成不足 5 秒时只重取快照。**客户端每轮都可能出现进度条。**

**本机对照结果。** 2026-12-31 连续几轮读取 1,094 个标的的桌面快照，未主动更新客户端缓存时仅几十个标的发生变化。执行一次 `refresh_cache(market="AG", force=True)` 耗时约 4.15 秒，随后有 963 个标的的快照与原快照不同。这个耗时和数量只反映本次实测。

增强行情合并查询，缺项或新增代码在 09:30 前至少隔 30 秒、09:30 起至少隔 60 秒才重查。官方[批量价量接口](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hce2o96aktmk.html)只列出证券代码列表参数，未承诺免刷新。本机对照测试中单次调用 `get_pricevol` 就触发了刷新弹窗，桌面行情适配器不调用该接口。

**盘中分钟线的限制。** 通达信[获取 K 线行情说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html)指出，桌面模式能读取哪些分钟数据取决于客户端版本、行情权限和本地下载情况。2026-12-31 在本机盘中调用 `get_market_data(period="1m")` 时，返回的最新记录只到前一交易日收盘。通达信[刷新历史 K 线缓存说明](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10fh9m6recg.html)还指出，`refresh_kline` 会在客户端显示加载界面，盘中下载分钟数据只能取得截至前一交易日的记录。项目不调用它强刷分时图。每轮桌面沪深北板块报价直接带回本机同日记录和已有采样走势，不为复用这些记录另发 TQ 请求。


**板块名单只读本机文件。** 自选股 `ZXG` 固定在首位，名单为空时保留空板块。只有确认删除单只成员时，实时板块才经客户端 `get_user_sector` 和 `get_stock_list_in_sector` 核实名单、执行删除并读回。程序不直接改写通达信文件，不清空板块或操作交易。

**手动采集与关联功能**沿用独立的客户端接口。本地库行情采集读取 `TESLA_TDX_HOME`（本机 `D:/tdx`），插件目录默认为 `<TESLA_TDX_HOME>/PYPlugins/user`，可通过 `TESLA_TQ_USER_DIR` 覆盖。数据维护页首次只读本机状态，手动刷新才探测客户端。大红球页可见时按当前股票首次加载分时，换股和手动刷新时重读。


---

## 2. 候选数据源（已调研，未接入）

| 名称 | 链接 | 许可 / 费用 | 是否需要 Token | 特点 | 状态 |
| --- | --- | --- | --- | --- | --- |
| AKShare | https://akshare.akfamily.xyz/ ｜ https://github.com/akfamily/akshare | 开源免费（MIT） | 否 | A 股/基金/期货/宏观，接口多，社区活跃 | 备选（TQ 不可用时再评估） |
| Tushare | https://tushare.pro | 免费 + 积分制 | 是（`TESLA_TUSHARE_TOKEN`） | 数据规范、字段统一，部分接口需积分 | 评估中 |
| BaoStock | http://baostock.com | 免费 | 否 | 历史行情稳定，实时性弱 | 备选 |
| 通达信 TQ 财务接口 | 本机安装目录见 `TESLA_TDX_HOME` | 商业客户端（用户本机已有） | 否（依赖本机客户端登录） | 可读财务等 | 财务未接入 |
| tdxpy 0.2.7 | [PyPI 发行页](https://pypi.org/project/tdxpy/0.2.7/) | MIT | 测试未使用数据服务 Key | 从 PyPI 获取该版本，评估直连行情站。分别测试本机 `connect.cfg` 的 `HQHOST` 和包内自带的通达信行情站 | 返回空数据或连接失败，仅评估，未接入项目运行 |
| 通达信客户端行情订阅 | [subscribe_hq](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h1104d65vr68.html) | 官方公开说明，遵循通达信许可 | 依赖客户端 | 查阅文档及本机 SDK。最多订阅 100 个代码，回调只通知更新，仍需另查行情 | 无法单独覆盖完整名单，未采用 |
| 通达信独立行情订阅 | [tqs.subscribe](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1hjbidnohpjn4/mindoc-1hlsf0u13l0d4.html) | 官方公开说明，遵循数据服务授权 | 是 | 查阅文档。异步推送含价格、昨收和刷新时间，可保存到文件 | 需 Key，项目未接入此订阅功能 |
| 通达信桌面 K 线读取与历史缓存刷新 | [get_market_data](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html)、[refresh_kline](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10fh9m6recg.html) | 官方公开说明，遵循通达信许可及行情权限 | 桌面模式依赖客户端及其行情权限 | 在线查阅并对照本机分钟线返回范围 | [分时读取](../backend/app/providers/tdx_quotes.py)按需使用 `get_market_data`。[桌面行情适配器](../backend/app/providers/tdx_independent.py)不调用 `refresh_kline` |
| 通达信屏幕导出和个人行情文件 | [屏幕导出](https://help.tdx.com.cn/function.html)、[个人行情数据](https://www.tdx.com.cn/article/vipdata.html) | 官方公开说明，遵循通达信许可 | 本次仅查阅说明 | 分别为当前屏幕内容导出与盘后日线包，未见全量秒级自动导出保证 | 未接入导出操作或在线下载，仅读取本机已有文件 |
| 东方财富 / 同花顺公开接口 | — | 商业站点公开数据 | 否 | 需自行解析，稳定性无保证 | 不用于本地库行情回退。大红球的主力大单接口见上文 |

> 接入时需新增 `backend/app/providers/<name>.py` 实现 `MarketDataProvider` 接口，并在本表把状态改为「已启用」。

### 2.1 通达信 TQ 实测结论（2026-12-11）

> 2026-12-14 更正：通达信实际安装路径为 **`E:\tdx`**（不是 `C:\new_tdx64`），TQ 插件位于 `E:\tdx\PYPlugins`；2026-12-14 已接入为默认数据源。
> 2026-12-17 更新：通达信已迁到 **`D:\tdx`**，安装目录改由配置项 `TESLA_TDX_HOME` 统一指定（本机 `D:/tdx`），代码中不再写死路径。

测试标的：`600519.SH`（历史深度另测 `000001.SZ`、`000002.SZ`）。仅读取，未写入项目数据库。

| 能力 | 结果 | 实测说明 |
| --- | --- | --- |
| 日/周/月 K 线 | 可 | 周期 `1d/1w/1mon` 均正常；字段 `Close/Open/High/Low/Volume/Amount/ForwardFactor/VolInStock` |
| 分钟 K 线 | 可 | `1m/5m/15m/30m/1h` 均正常；`60m`、`tick` 不支持（返回空） |
| 分时图 | 部分 | **无逐笔/分笔 tick**；可用 `1m` K 线还原分时。快照可读最新价、均价、内外盘、五档盘口 |
| 个股每日其他数据 | 部分 | `get_more_info` 返回 88 项当前日指标：换手率、总/流通市值、PE、PB、股息率、L2 笔数、委托量等；历史每日扩展值未直接提供 |
| 大单/资金流 | 当前不可用 | 无专用大单接口；`get_exday_data` 的大/中/小单结构全为 0，`get_gpjy_value` 返回 `None`；`get_more_info` 仅提供 L2 笔数/委托量 |
| 财务/股本/分红 | 部分 | `get_stock_info`（63 项）、`get_gb_info`、`get_divid_factors` 可用；`get_financial_data` 需专业财务数据，当前为空 |
| 历史深度（日线） | 因股而异 | `000001.SZ` 最早 **1991-04-03**；`600519.SH` 最早 **2003-06-04**；`000002.SZ` 仅到 2021-08-02（本地数据缺失） |
| 历史深度（分钟） | 滚动窗口 | `1m` 约 **2026-07-16** 起（约 4 个月）；`5m/30m` 约 **2026-05-06** 起（约 7 个月）；分钟数据截至 2026-12-10，当日 12-11 尚未出 |

其他限制：
- 分钟 K 线刷新（`refresh_kline`）后仍只到 2026-12-10，当日分钟数据未生成；
- `connect.cfg` 中 `HasExDay=0`，扩展日数据（大单/资金细分）当前未启用；
- K 线 `Volume` 单位为**股**，`Amount` 单位为**万元**；快照 `Volume` 单位为**手**，接入时需统一换算。

---

## 3. 参考资源

| 名称 | 链接 | 用途 |
| --- | --- | --- |
| FastAPI 文档 | https://fastapi.tiangolo.com/ | 后端框架用法 |
| Pydantic Settings | https://docs.pydantic.dev/latest/concepts/pydantic_settings/ | 配置读取 |
| Vue 3 文档 | https://cn.vuejs.org/ | 前端框架 |
| Element Plus | https://element-plus.org/zh-CN/ | UI 组件 |
| Vite 文档 | https://cn.vitejs.dev/ | 构建与开发服务器 |
| conda 文档 | https://docs.conda.io/ | 环境管理 |

---

## 4. 登记模板

| 名称 | 类型 | 链接 | 许可 | 获取方式 | 用途 | 状态 | 接入位置 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `<名称>` | 行情/宏观/文件/模型权重… | `<URL>` | `<MIT/商业/免费>` | `<API/SDK/下载>` | `<用法>` | 评估中 / 已启用 / 已停用 | `<文件路径>` |

---

## 5. 变更记录

| 日期 | 操作 | 内容 |
| --- | --- | --- |
| 2026-12-10 | 登记 | mock 占位数据源（已启用） |
| 2026-12-10 | 登记 | AKShare、Tushare、BaoStock 候选（评估中，未接入） |
| 2026-12-11 | 验证 | 通达信 TQ：本机客户端 7.73 连通性通过（初始化 + 交易日历 + 600519.SH 日线读取）；尚未接入项目 |
| 2026-12-11 | 实测 | TQ 能力摸底：日/周/月/分钟 K 线可取；无逐笔 tick；大单数据当前不可用；日线最早 1991-04-03，1m 约 4 个月 |
| 2026-12-14 | 更正 | 通达信安装路径更正为 `E:\tdx`，TQ 插件目录 `E:\tdx\PYPlugins\user` |
| 2026-12-14 | 启用 | 通达信 TQ 接入为默认行情数据源（`app/providers/tdx_tq.py`），各级别 K 线 + 分时（1m 还原）写入本地库；东财/同花顺不接入 |
| 2026-12-12 | 登记 | fupan_sys 本地历史数据（14 条问题 + 1 条每日陈述）已迁入 `<data_dir>/fupan` |
| 2026-12-12 | 变更 | 复盘记录改为纯文本存储：`<data_dir>/fupan/问题清单/` 与 `<data_dir>/fupan/每日陈述/YYYY/YYYY-MM.md`，`fupan.db` 已导出后删除 |
| 2026-12-17 | 变更 | 通达信安装目录改由配置项 `TESLA_TDX_HOME` 统一指定（本机 `D:/tdx`），TQ 插件目录自动取 `<TESLA_TDX_HOME>/PYPlugins/user`；旧路径 `E:\tdx` 不再使用 |
| 2026-12-30 | 接入 | 实时板块通过 TQ 和本机板块文件只读同步用户自定义板块，未接入实时报价，未写入客户端或数据库。 |
| 2026-12-30 | 更新 | 实时板块接入 TQ 快照、日线和交易日历，改为事件触发刷新目录。本机保存最后一份板块内容及独立顺序，缺失报价不填模拟值。 |
| 2026-12-30 | 更新 | 实时板块启用 TQ 批量报价与同日涨跌停价。另评估同一客户端的 `get_zdt_data`，盘后实测状态全零，未采用。排序文件增加置顶与锁定状态。 |
| 2026-12-30 | 更新 | 读取 TQ 快照的 `Zangsu`，只读核对本机 `ZFPeriod=3`，与用户截图的 16 行涨速吻合。曾评估用 TQ 的 1 分钟线计算，未采用。 |
| 2026-12-30 | 更新 | 单板展开启用通达信 1 分钟线绘制简图。检查本机 TQ 方法、快照与扩展字段，未发现成品简图。样本中的美股和香港指数未返回分钟线。涨速仍直接读取 `Zangsu`。 |
| 2026-12-31 | 接入 | 实时板块只读同步通达信自选股 `ZXG`，固定置顶。批量快照启用 `get_market_snapshot_batch`，同日涨跌停价启用 `get_more_info_batch`。 |
| 2026-12-31 | 接入 | 行情总览通过 `GET /api/v1/indices` 读取同一通达信客户端的五个指数和分时，按用户确认的 `880008.SH` 取全A等权。未新增依赖。 |
| 2026-12-31 | 接入 | 实时板块新增 `POST /api/v1/sectors/remove-stock`，通过 TQ `del_user_block` 删除经确认的单只成员并读回核验。另登记 `send_user_block`，仅限实测辅助使用。 |
| 2026-12-31 | 接入 | 实时板块使用独立的本机 SQLite 标签库。行情总览通过 `GET /api/v1/indices/stocks` 复用板块报价缓存，旧接口 `/api/v1/stocks` 独立保留。 |
| 2026-12-31 | 更新 | 交易日 09:15 起读取指数和个股的竞价快照，指数分钟线在最新一分钟未到时最多补查两次。 |
| 2026-12-31 | 停用 | 原 TQ 客户端快照与 K 线轮询触发看盘刷新进度条。板块目录及名称改读本机文件，数据维护页默认只读本地状态，大红球页取消同股分时轮询。 |
| 2026-12-31 | 评估 | [tdxpy 0.2.7](https://pypi.org/project/tdxpy/0.2.7/)（MIT）测试本机及包内行情站，返回空数据或连接失败，未接入运行。 |
| 2026-12-31 | 接入 | 自动行情仅使用[通达信独立数据服务](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1hjbgqpdhv114.html)的 `tqserver.py` 和 `TdxAiData.dll`，本机待配置数据服务 Key。缺少 Key 不发上游请求，不回退到看盘客户端。竞价图改为页面实收涨跌幅采样。 |
| 2026-12-31 | 核验 | [通达信快照字段](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1hjbidnohpjn4/mindoc-1hlir5r0t9hgc.html)及[版本说明](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/TdxQuantVersion.html)为官方公开说明，在线查阅，未复制或分发。独立服务的原生涨速字段未指定周期，实时板块如实标为涨速。 |
| 2026-12-31 | 核验 | 查阅通达信官方[缓存刷新说明](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10f9145us1g.html)、[批量价量](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1hce2o96aktmk.html)、客户端及后台订阅、屏幕导出和盘后文件说明。单次 `get_pricevol` 本机对照测试触发刷新弹窗，已排除该客户端取价方式。 |
| 2026-12-31 | 接入 | 未配置 Key 时改用[本机行情文件](../backend/app/providers/tdx_local_files.py)。只读 `.tnf`、`.tfz`、`.day` 和竞价时段的 `.auc2`。约每 1.5 秒检查一次，覆盖不全，报价可能滞后。有 Key 时保留独立数据服务。 |
| 2026-12-31 | 调整 | 为优先显示实时行情，未配置独立服务授权时改用[共享桌面 TQ 连接](../backend/app/providers/tdx_independent.py)。批量快照和增强行情分开调度，桌面会话异常后 10 秒内使用本机缓存。名单仍只读本机文件。首次取价和客户端刷新缓存时仍可能出现进度条。 |
| 2026-12-31 | 调整 | [行情总览和实时板块](realtime-sectors.md#行情与时间)改为页面可见时每 30 秒自动刷新，前后端共同控制。手动刷新使用 `force=true`，可随时发起。 |
| 2026-12-31 | 调整 | 桌面会话异常后暂停自动重连 30 秒，竞价期间增强行情补查至少间隔 30 秒，09:30 后至少间隔 60 秒。盘中遇到 SDK 只返回昨日分钟线时，优先以[同日文件和会话采样](../backend/app/providers/tdx_local_quotes.py)补图。未采到的时段保留空白。 |
| 2026-12-31 | 核验及接入 | 查阅官方 [get_market_data](https://help.tdx.com.cn/quant/docs/markdown/mindoc-1ctuhthaq5qmg/mindoc-1h10g60jt68sc.html) 和 [refresh_kline](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10fh9m6recg.html) 说明。本机盘中分钟线仅至上个交易日收盘。整批沪深北板块行情复用已有走势，不强制下载。项目数据目录的 `tdx_chart_samples.jsonl` 保存当日实收快照和时间，重启恢复，跨日清理。 |
| 2026-12-31 | 核验及接入 | 经本机对照，接入[通达信 A 股行情缓存刷新](https://help.tdx.com.cn/quant/docs/markdown/ctx.stock.md/mindoc-1h10f9145us1g.html)。自动更新最多每 30 秒一次，手动可提前，更新完成后 5 秒内复用。一次实测约 4.15 秒，1,094 个标的中 963 个快照有变化，客户端每轮都可能显示进度条。上证桌面快照按 `999999.SH` 读取，对外仍为 `000001.SH`。 |
| 2026-12-31 | 归档 | 从已有本地行情库和交易日历生成[历史行情快照](../data/snapshot-20261231/manifest.json)，保留按证券存储的原始 Parquet、目录库和采集状态。按日副本可用[恢复工具](../backend/app/tasks/restore_snapshot.py)重建。保留原数据来源和许可条件，未引入新的外部数据源。 |
