# 数据源与外部资源登记

> 记录本项目**调用的数据源、下载的外部资源、参考链接**（含未接入的候选）。
> 规则：每发现/新增一个数据源或外部资源，必须登记：名称、链接、许可、获取方式、用途、状态、接入位置。
> **密钥/Token 一律不写在本文件**，只记录其在环境变量中的名称（如 `TESLA_TUSHARE_TOKEN`）。
> 最后更新：2026-12-12

---

## 1. 当前启用

| 名称 | 类型 | 链接 | 许可 | 获取方式 | 用途 | 状态 | 接入位置 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock（内置） | 占位数据 | 无 | 项目自有 | 本地生成，固定种子 | 前后端联调，不依赖网络 | **已启用** | [backend/app/providers/mock.py](../backend/app/providers/mock.py) |
| fupan_sys 本地历史数据 | 本地文件迁移 | `E:\fupan_sys`（不在本仓库内） | 项目自有 | 一次性脚本读取 `问题记录/问题清单.md`、`每日陈述/YYYY/MM/YYYY-MM-DD.md` 导入 | 复盘记录的历史问题与每日陈述 | **已迁移**（导入后不再依赖源目录） | [backend/data/fupan/](../backend/data/fupan) |

数据源切换方式：修改 `TESLA_DATA_PROVIDER`（默认 `mock`）。

---

## 2. 候选数据源（已调研，未接入）

| 名称 | 链接 | 许可 / 费用 | 是否需要 Token | 特点 | 状态 |
| --- | --- | --- | --- | --- | --- |
| AKShare | https://akshare.akfamily.xyz/ ｜ https://github.com/akfamily/akshare | 开源免费（MIT） | 否 | A 股/基金/期货/宏观，接口多，社区活跃 | 评估中 |
| Tushare | https://tushare.pro | 免费 + 积分制 | 是（`TESLA_TUSHARE_TOKEN`） | 数据规范、字段统一，部分接口需积分 | 评估中 |
| BaoStock | http://baostock.com | 免费 | 否 | 历史行情稳定，实时性弱 | 备选 |
| 通达信 TQ（TQ 数据接口） | 本机安装 `C:\new_tdx64`（通达信金融终端64 7.73） | 商业客户端（用户本机已有） | 否（依赖本机客户端登录） | 本机 Python 加载 `PYPlugins\TPythClient.dll`，`tq.initialize(__file__)`；可读 A 股/港股/美股/期货 K 线、快照、财务等 | **连通性已验证（2026-12-11），未接入** |

> 接入时需新增 `backend/app/providers/<name>.py` 实现 `MarketDataProvider` 接口，并在本表把状态改为「已启用」。

### 2.1 通达信 TQ 实测结论（2026-12-11）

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
| 2026-12-12 | 登记 | fupan_sys 本地历史数据（14 条问题 + 1 条每日陈述）已迁入 `backend/data/fupan.db` |
| 2026-12-12 | 变更 | 复盘记录改为纯文本存储：`backend/data/fupan/问题清单/` 与 `backend/data/fupan/每日陈述/YYYY/YYYY-MM.md`，`fupan.db` 已导出后删除 |
