# 数据源与外部资源登记

## 同花顺 Level2 主力大单（大红球圆圈数据）

| 项 | 内容 |
| --- | --- |
| 名称 | 同花顺 Level2 `mainMonitorDetail` 主力大单 |
| 接口 | `https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode=六位代码` |
| 请求要求 | GET；`Referer: http://stockpage.10jqka.com.cn/`；普通 User-Agent；返回 gzip 压缩 JSON |
| 用途 | 「大红球」页面分时图上的红绿大单圆圈（`tradetype` 1 买 / 2 卖，`money` 单位元） |
| 接入位置 | `backend/app/services/bigorder_service.py`、`backend/app/services/intraday_service.py` |
| 限流约定 | 一股一请求；官方建议单股缓存 30～60 秒（明确需要可缩到 15～30 秒）；本项目按用户要求改为 2 秒刷新一次（单股约 0.5 次/秒，仍在文档「总速率约 2 次/秒以内」的有效范围），连续失败时退避 30 秒 |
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

## 1. 当前启用

| 名称 | 类型 | 链接 | 许可 | 获取方式 | 用途 | 状态 | 接入位置 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock（内置） | 占位数据 | 无 | 项目自有 | 本地生成，固定种子 | 前后端联调，不依赖网络 | **已启用** | [backend/app/providers/mock.py](../backend/app/providers/mock.py) |
| 通达信 TQ 自定义板块 | 本机接口 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可 | 从 `TESLA_TDX_DIR` 下加载 `PYPlugins/sys/tqcenter.py` 和 `PYPlugins/TPythClient.dll`，客户端需启动并登录 | 只读用户板块目录、顺序和成分 | **已启用，仅实时板块** | [tdx_sectors.py](../backend/app/providers/tdx_sectors.py) |
| 通达信本地板块和名称缓存 | 本机文件 | [配置示例](../backend/.env.example) | 同上 | 只读安装目录下 `T0002/blocknew/blocknew.cfg`、目录中指定的 `.blk` 及 `T0002/hq_cache/tdxmgag.cfg` | 检查空目录，补齐 TQ 跳过的跨市场代码和部分美股名称 | **已启用，仅实时板块** | [tdx_sectors.py](../backend/app/providers/tdx_sectors.py) |
| 通达信 TQ 快照、日线与交易日历 | 本机接口 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可与行情权限 | 只读 `get_market_snapshot`、`get_market_data` 和 `get_trading_calendar` | 计算当前板块成分的百分比涨跌幅 | **已启用，仅实时板块** | [tdx_quotes.py](../backend/app/providers/tdx_quotes.py) |
| 通达信涨速与本机涨速周期 | 本机接口、设置文件 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可与行情权限 | 仅核对安装目录下 `T0002/user.ini` 中的 `ZFPeriod`，取 `get_market_snapshot` 的 `Zangsu` | 周期为 3 分钟时展示客户端原始涨速百分数 | **已启用，仅实时板块** | [周期核对](../backend/app/providers/tdx_sectors.py)、[涨速读取](../backend/app/providers/tdx_quotes.py) |
| 通达信 TQ 日内分钟价格 | 本机接口 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可与行情权限 | 只读 `get_market_data(period="1m", count=240, fill_data=False)` 的 Open、Close | 沪深北标的分时简图 | **已启用，仅单板展开** | [取数](../backend/app/providers/tdx_quotes.py)、[绘制](../frontend/src/views/StockSparkline.vue) |
| 通达信 TQ 批量报价和涨跌停价 | 本机接口 | [配置示例](../backend/.env.example) | 用户已有商业客户端，遵循其许可与行情权限 | 只读 `get_pricevol` 和 `get_more_info` 的 `HqDate`、`ZTPrice`、`DTPrice` | 境内批量获取现价与昨收，核对交易日和涨跌停价 | **已启用，仅实时板块** | [tdx_quotes.py](../backend/app/providers/tdx_quotes.py) |
| 板块内容和显示顺序 | 项目本机文件 | [快照与排序文件的保存位置](realtime-sectors.md#排序置顶与锁定) | 限本机使用 | 成功读取后保存内容，另存顺序、置顶和锁定状态 | 离线查看和持久化排序，不写回通达信 | **已启用** | [sector_service.py](../backend/app/services/sector_service.py) |
| fupan_sys 本地历史数据 | 本地文件迁移 | `E:\fupan_sys`（不在本仓库内） | 项目自有 | 一次性脚本读取 `问题记录/问题清单.md`、`每日陈述/YYYY/MM/YYYY-MM-DD.md` 导入 | 复盘记录的历史问题与每日陈述 | **已迁移**（导入后不再依赖源目录） | `<data_dir>/fupan/`（`TESLA_DATA_DIR`） |
| 通达信 TQ（TQ 数据接口） | 本机行情终端 | 本机 `E:\tdx`（`TdxW.exe`） | 商业客户端（用户本机已有） | 本机 Python 加载 `E:\tdx\PYPlugins\user\tqcenter.py`，`tq.initialize(<真实 py 路径>)` 连接运行中的客户端 | **本地库行情数据源**：A 股各级别 K 线（1m/5m/30m/1d/1w/1mon）+ 分时（1m 还原） | **已启用** | [backend/app/providers/tdx_tq.py](../backend/app/providers/tdx_tq.py) |

行情总览使用 `TESLA_DATA_PROVIDER`（默认 `mock`）。实时板块独立配置，仅读取 `get_user_sector()` 返回的自定义板块，再用 `get_stock_list_in_sector(code, block_type=1, list_type=1)` 读取成员。系统板块和独立自选股列表不参与同步。代码可悬停查看。查询涨速时一并读取快照中的 Now 和 LastClose。其他境内标的优先取批量报价，缺项再查单只快照，收盘后使用日期核验过的日线 Close。港美市场使用本机快照，按当地工作日和常规时段安排更新，未接入独立的境外节假日日历。

本地库行情采集固定使用通达信 TQ。插件目录默认为 `E:\tdx\PYPlugins\user`，可通过 `TESLA_TQ_USER_DIR` 覆盖。此设置与实时板块的安装目录配置独立。

---

## 2. 候选数据源（已调研，未接入）

| 名称 | 链接 | 许可 / 费用 | 是否需要 Token | 特点 | 状态 |
| --- | --- | --- | --- | --- | --- |
| AKShare | https://akshare.akfamily.xyz/ ｜ https://github.com/akfamily/akshare | 开源免费（MIT） | 否 | A 股/基金/期货/宏观，接口多，社区活跃 | 备选（TQ 不可用时再评估） |
| Tushare | https://tushare.pro | 免费 + 积分制 | 是（`TESLA_TUSHARE_TOKEN`） | 数据规范、字段统一，部分接口需积分 | 评估中 |
| BaoStock | http://baostock.com | 免费 | 否 | 历史行情稳定，实时性弱 | 备选 |
| 通达信 TQ 财务接口 | 本机安装 `C:\new_tdx64`（通达信金融终端64 7.73） | 商业客户端（用户本机已有） | 否（依赖本机客户端登录） | 可读财务等 | 财务未接入，板块及行情读取见上表 |
| 东方财富 / 同花顺公开接口 | — | 商业站点公开数据 | 否 | 需自行解析，稳定性无保证 | 不用于本地库行情回退。大红球的主力大单接口见上文 |

> 接入时需新增 `backend/app/providers/<name>.py` 实现 `MarketDataProvider` 接口，并在本表把状态改为「已启用」。

### 2.1 通达信 TQ 实测结论（2026-12-11）

> 2026-12-14 更正：通达信实际安装路径为 **`E:\tdx`**（不是 `C:\new_tdx64`），TQ 插件位于 `E:\tdx\PYPlugins`；2026-12-14 已接入为默认数据源。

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
| 2026-12-30 | 接入 | 实时板块通过 TQ 和本机板块文件只读同步用户自定义板块，未接入实时报价，未写入客户端或数据库。 |
| 2026-12-30 | 更新 | 实时板块接入 TQ 快照、日线和交易日历，改为事件触发刷新目录。本机保存最后一份板块内容及独立顺序，缺失报价不填模拟值。 |
| 2026-12-30 | 更新 | 实时板块启用 TQ 批量报价与同日涨跌停价。另评估同一客户端的 `get_zdt_data`，盘后实测状态全零，未采用。排序文件增加置顶与锁定状态。 |
| 2026-12-30 | 更新 | 读取 TQ 快照的 `Zangsu`，只读核对本机 `ZFPeriod=3`，与用户截图的 16 行涨速吻合。曾评估用 TQ 的 1 分钟线计算，未采用。 |
| 2026-12-30 | 更新 | 单板展开启用通达信 1 分钟线绘制简图。检查本机 TQ 方法、快照与扩展字段，未发现成品简图。样本中的美股和香港指数未返回分钟线。涨速仍直接读取 `Zangsu`。 |
