# 架构说明 — 股票辅助系统（tesla_sys）

> 本文档描述系统分层、目录职责、接口约定，以及 **Trae 智能体在本项目中的协作方式与可操作范围**。
> 更新日期：2026-12-12

---

## 1. 目标与边界

| 项 | 说明 |
| --- | --- |
| 系统目标 | 辅助用户获取股票数据 → 分析 → 存档，最终形成个人可用的研究工具 |
| 当前阶段 | 前后端骨架已跑通，行情使用 **mock 占位数据**；本地数据库框架已建好（暂无真实数据）；复盘记录（问题/每日陈述）已落地 |
| 明确不做（当前） | 真实行情源、用户体系、交易下单；复盘记录**不做专家审核、不做关键字标注、不做总结点评** |
| 后续可扩展 | AKShare/Tushare 数据源、指标与策略分析模块、回测引擎 |

---

## 2. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 运行环境 | Miniconda（conda 环境 `tesla`，Python 3.11） | 负责 Python 版本与依赖隔离 |
| 后端 | FastAPI + Uvicorn + Pydantic v2 | 自动生成 `/docs` 交互文档 |
| 前端 | Vue 3 + Vite 6 + TypeScript + Element Plus | 数据面板类界面 |
| 通信 | REST + JSON，开发期 Vite 代理 `/api` | 无跨域配置负担 |
| 存储 | 行情：DuckDB（元数据/查询）+ Parquet 数据湖（明细）；复盘记录：本地 Markdown（`<data_dir>/fupan/`） | 行情列式存储按时间分区；复盘为纯文本，不依赖数据库 |

---

## 3. 分层架构

```
┌─────────────────────────────────────────────┐
│ 前端 frontend (Vue3 + Element Plus)          │
│  src/views/StockBoard.vue  ← 行情页           │
│  src/views/FupanBoard.vue  ← 复盘记录页       │
│  src/api/client.ts         ← 接口封装(fetch)  │
└───────────────────┬─────────────────────────┘
                    │ HTTP /api/v1（Vite 代理 8000）
┌───────────────────▼─────────────────────────┐
│ 后端 backend (FastAPI)                       │
│  api/v1/endpoints  ← 路由与参数校验           │
│  services          ← 业务逻辑（组装/计算）     │
│  providers         ← 数据源抽象 + 实现         │
│  db                ← 数据库读写（DuckDB+Parquet）│
│  schemas           ← Pydantic 数据模型         │
│  core.config       ← 配置（env 前缀 TESLA_）   │
└───────────────────┬─────────────────────────┘
                    │ 外部行情 API / 本地行情库 / 本地 md
              （mock / akshare / tushare → data/ ；复盘 → data/fupan）
```

**依赖方向单向向下**：endpoints → services → providers/schemas，禁止反向依赖。

---

## 4. 目录职责

| 路径 | 职责 |
| --- | --- |
| [backend/app/main.py](backend/app/main.py) | 应用工厂、CORS、路由挂载 |
| [backend/app/api/router.py](backend/app/api/router.py) | v1 路由聚合 |
| [backend/app/api/v1/endpoints/](backend/app/api/v1/endpoints) | 各资源接口实现 |
| [backend/app/services/](backend/app/services) | 业务逻辑，不直接依赖具体数据源 |
| [backend/app/providers/](backend/app/providers) | 数据源接口与实现（`base.py` / `mock.py` / `tdx_tq.py`） |
| [backend/app/db/](backend/app/db) | 本地数据库：DuckDB 目录库 + Parquet 数据湖读写 |
| [backend/app/schemas/](backend/app/schemas) | 请求/响应模型 |
| [backend/app/core/config.py](backend/app/core/config.py) | 配置中心，支持 `.env` |
| [<data_dir>/fupan/](#80-数据根目录与项目分离) | 复盘记录数据目录（纯文本 md，见 5.1；不入版本库） |
| [frontend/src/views/](frontend/src/views) | 页面视图（行情 / 复盘记录 / 数据维护） |
| [frontend/src/api/client.ts](frontend/src/api/client.ts) | 后端接口封装与类型定义 |
| [docs/agent-ops/](docs/agent-ops) | 对话与指令记录（R1） |

---

## 5. 接口约定（v1）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health` | 健康检查，返回应用名/版本/当前数据源 |
| GET | `/api/v1/stocks` | 股票列表（代码、名称、最新价、涨跌幅） |
| GET | `/api/v1/stocks/{symbol}` | 单只股票行情，未找到返回 404 |
| GET | `/api/v1/notes/questions` | 问题清单，可按 `stars`（1–5）筛选 |
| POST | `/api/v1/notes/questions` | 新增问题，编号 `Q0NN` 自动顺延 |
| GET | `/api/v1/notes/statements` | 每日陈述列表，可按 `date=YYYY-MM-DD` 筛选 |
| POST | `/api/v1/notes/statements` | 追加每日陈述，时间取当前系统时间 |
| GET | `/api/v1/data/status` | 数据维护概览：数据源状态、双份存储根目录、各数据集覆盖、数据源最新时间、入库日志 |
| GET | `/api/v1/data/log` | 最近入库日志，可按 `limit` 限制条数 |
| POST | `/api/v1/data/sync` | 从通达信 TQ 增量同步 K 线/分时，写入双份存储 |

- 统一前缀 `/api/v1`，由 `TESLA_API_PREFIX` 控制。
- 行情面板数据源由 `TESLA_DATA_PROVIDER` 决定，当前仅支持 `mock`；未实现的数据源会显式报错，不静默降级。
- 本地库采集固定走通达信 TQ（`app/providers/tdx_tq.py`），TQ 不可用时直接返回 503 与原因，不降级到其它来源。

### 5.1 复盘记录（问题 / 每日陈述）

- **定位**：记录用户口述的问题与每日行情陈述，**问题只记不答、陈述不总结不点评**，不设专家审核与关键字标注。
- **存储**：纯文本 Markdown，目录 `<data_dir>/fupan/`：

```
<data_dir>/fupan/
├── 问题清单/
│   ├── 问题清单-001.md      # Q001–Q100
│   └── 问题清单-002.md      # Q101–Q200，满 100 条自动开新册
└── 每日陈述/
    └── 2026/
        └── 2026-12.md       # 该月全部陈述，按日期分节、按条追加
```

- **格式**：问题条目 `## Q001 · 2026-12-10 · ★★★☆☆`；陈述 `## 日期` + `### 第 N 条 · HH:MM`；正文逐行 `- 文本`。
- **编号与时间**：问题编号 `Q0NN` 自动顺延，陈述时间取系统当前时间；写入时后端重排整册/整月文件，保证顺序稳定。
- **已有数据**：来自 `E:\fupan_sys`（原 WorkBuddy 项目）的 14 条问题与 1 条每日陈述，已迁入上述文件；源项目本身不并入本仓库。

### 5.2 数据维护（行情采集）

- **数据源**：通达信 TQ（`app/providers/tdx_tq.py`），要求本机 `TdxW.exe` 运行中；插件目录默认 `E:\tdx\PYPlugins\user`，可用 `TESLA_TQ_USER_DIR` 覆盖。
- **采集范围**：日/周/月/分钟 K 线（`1d/1w/1M/1m/5m/30m`）+ 分时（TQ 无逐笔，用 1 分钟 K 线还原并落 `ticks`）。
- **落库映射**：`1m→bars_1m`、`5m→bars_5m`、`30m→bars_30m`、`1d→bars_1d`、`1w→bars_1w`、`1M→bars_1mo`、`ticks→ticks`。
- **增量策略**：已有足量历史的证券按库内最新时间回补重叠区间；新证券或历史过短的按首次根数（日线 250、周线 300、月线 120）全量拉取。
- **单位换算**：TQ K 线 `Volume`=股、`Amount`=万元，入库统一为股/元。
- **页面**：`数据维护`（`frontend/src/views/DataBoard.vue`）展示库内覆盖区间、行数、更新时间、数据源最新时间、待更新标记，提供「同步全部 / 单数据集同步」。

---

## 6. 本地运行

```powershell
# 后端（conda 环境 tesla 已创建）
conda activate tesla
cd backend
uvicorn app.main:app --reload --port 8000
# 文档：http://127.0.0.1:8000/docs

# 前端
cd frontend
npm install
npm run dev
# 页面：http://localhost:5173
```

---

## 7. Trae 智能体协作约定

### 7.1 沟通记录
用户的每条需求/指令与智能体的处理过程，按 `CONV-YYYYMMDD-NNN` 逐条追加到 `docs/agent-ops/log/<日期>.md`，规则见 [AGENTS.md](AGENTS.md) 的 R1。这是本项目最基本的制度，不因任务简单而省略。

### 7.2 智能体可操作范围

| 范围 | 允许 | 说明 |
| --- | --- | --- |
| 代码 | 读取、创建、修改 `backend/`、`frontend/`、`docs/` 内文件 | 遵循最小改动 |
| 日志 | 追加当日日志文件 | 不改写历史条目 |
| 运行 | 启动/停止本地后端、前端、构建、安装依赖 | 端口 8000 / 5173 |
| 环境 | 在 conda 环境 `tesla` 内安装 Python 依赖 | 不擅自改 Python 版本 |
| 前端依赖 | `npm install` 及构建 | 不升级大版本 |
| 依赖管理 | 修改 `requirements.txt` / `package.json` | 需在日志中说明理由 |

### 7.3 禁止 / 需授权

| 操作 | 约束 |
| --- | --- |
| `git commit` / `git push` / 强推 / 回滚 | **必须用户明确授权**（R3） |
| 建数据库、接入真实数据源 | 需用户确认后执行 |
| 删除文件、重命名目录 | 先说明影响再执行 |
| 写入密钥/凭据 | 一律禁止，日志中敏感值脱敏（R6） |
| 全局环境变量、系统级安装 | 需说明理由并获授权 |

### 7.4 协作流程
1. 读 `AGENTS.md` + 当日日志；
2. 读相关代码后动手；
3. 追加日志条目（含命令、输出、失败原因）；
4. 回复用户并说明记录编号。

---

## 8. 本地数据库（DuckDB + Parquet）

行情数据量大（全 A 股 1 分钟线每年约 3 亿行），且回测需要按时间范围做列式扫描。
因此采用 **DuckDB 目录库 + Parquet 数据湖** 的组合，而不是 SQLite/关系库：

- **Parquet**：行情明细按列压缩（zstd）、按时间分区，扫描快、体积小、可增量追加；
- **DuckDB**：嵌入式、无服务进程，直接对 Parquet 做 SQL 查询（分区裁剪 + 谓词下推），
  同时存放"小表"（证券信息、交易日历、复权因子、数据覆盖、入库日志）；
- 单文件目录库 + 纯文件数据湖，全部落在「数据根目录」下，可直接备份/迁移。

### 8.0 数据根目录与项目分离

数据（可能几十 GB 到几百 GB）不放在项目里，全部由配置项 **`TESLA_DATA_DIR`** 决定：

| 项 | 说明 |
| --- | --- |
| 配置位置 | `backend/.env`（本机配置，已被 `.gitignore` 排除），或同名环境变量 |
| 当前本机 | `TESLA_DATA_DIR=E:/tesla_sys_data`（项目内已无 `data/` 目录） |
| 默认值 | 未配置时退回项目内 `data/`（仅供开发调试） |
| 解析规则 | 支持绝对路径与 `%VAR%`/`~`；启动时统一 `expanduser().resolve()` |
| 目录内容 | `market/`（行情双份冗余）、`catalog.duckdb`、`calendar/`（交易日历）、`fupan/`（复盘 md）、`_jobs/`（任务日志） |
| 迁移命令 | `python -m app.tasks.relocate_data E:/tesla_data`：搬数据 + 自动改写 `backend/.env` |

所有读写都经 `app.core.config.get_settings().data_dir`：`MarketStore`、`CalendarStore`、`DayStatusStore`、`TaskRunner`、`note_service` 均无硬编码路径。

### 8.1 目录与文件（双份冗余）

同一份行情按两种组织方式各存一份，互为冗余：

- **按股票代码**：便于从个股出发，一眼看全它的全部历史；
- **按日期**：便于从某天/某段时间出发，横向对比全市场。

```
data/                                   # 默认由 TESLA_DATA_DIR 覆盖
├── catalog.duckdb                      # 元数据 + 查询视图（指向"按股票"这一份）
└── market/
    ├── by_symbol/                      # 冗余一：以股票代码为顶层
    │   └── 600519.SH/
    │       ├── 1d/2026-11.parquet      # 日 K，按月一个文件
    │       ├── 1w/2026.parquet         # 周 K，按年一个文件
    │       ├── 1mo/2026.parquet        # 月 K，按年一个文件
    │       ├── 1m/2026-12-11.parquet   # 1 分钟 K，按交易日一个文件
    │       ├── 5m/2026-12-11.parquet
    │       ├── 30m/2026-12-11.parquet
    │       ├── ticks/2026-12-11.parquet
    │       └── daily/2026-12.parquet   # 每日估值/市值等
    └── by_date/                        # 冗余二：以日期为顶层
        └── 2026/12/11/600519.SH/
            ├── 1d.parquet
            ├── 1m.parquet  5m.parquet  30m.parquet  ticks.parquet
            └── 1w.parquet  1mo.parquet
```

文件粒度按"每日增量重写成本"确定：
- 分钟线/分时按**交易日**一天一个文件，每天只重写当天，不动历史；
- 日线按**月**、周线/月线按**年**一个文件，单文件体量可控；
- 写入默认 `replace`：先读已有文件、按主键去重再原子替换，重复同步不会产生重复行。

> 周线/月线在"按日期"这一份里落在其**结束日**目录下（如周线落在当周最后一个交易日）。

### 8.2 数据集

| 数据集 | 内容 | 分区 | 主键 |
| --- | --- | --- | --- |
| `ticks` | 分时/逐笔快照（价格、成交量、盘口） | 日 | symbol + ts |
| `bars_1m` / `bars_5m` / `bars_30m` | 分钟 K 线 | 日 | symbol + ts |
| `bars_1d` | 日 K 线 | 月 | symbol + ts |
| `bars_1w` / `bars_1mo` | 周/月 K 线 | 年 | symbol + ts |
| `daily_extra` | 每日估值、市值、换手等；扩展指标放 `extras` JSON | 月 | symbol + trade_date |

K 线统一列：`symbol, ts, open, high, low, close, pre_close, volume, amount, trade_count, vwap`。

### 8.3 约定

- **代码格式**：`600519.SH`、`000001.SZ`、`000300.SH`（交易所后缀统一）；
- **时间**：全部为北京时间（naive `TIMESTAMP`），日线 `ts` 取当日 15:00；
- **价格**：只存原始价（不复权），复权因子放 `adjust_factors` 表，回测时再计算；
- **写入语义**：默认 `replace`，按主键去重后重写受影响文件，并同时写入 `by_symbol` 与 `by_date`
  两份冗余；重复入库不会产生重复行。`append` 仅用于一次性高速导入；
- **元数据表**：`securities`（证券信息，`extras` 可放零散扩展字段）、
  `security_attributes`（证券扩展属性当前值）、
  `security_attribute_history`（属性历史版本，按 `valid_from` 保留变更）、
  `trading_calendar`（交易日历）、`adjust_factors`（复权因子）、
  `partition_stats`（分区级行数/时间范围）、`data_coverage`（由分区统计聚合）、
  `ingest_log`（入库日志）。

### 8.4 初始化与使用

```powershell
conda activate tesla
cd backend
python -m app.db.init_db                 # 建 data/ 目录、catalog.duckdb 与数据集视图
```

```python
from app.db import MarketStore

store = MarketStore()                    # 默认使用项目 data/
store.write_bars("1d", rows)             # rows: list[dict] 或 pyarrow.Table
table = store.read_bars("1d", "600519.SH", start="2026-01-01", end="2026-12-31")
table.to_pylist()

# 回测可直接写 SQL（视图名 = 数据集名）
store.query("SELECT symbol, avg(amount) FROM bars_1d GROUP BY symbol")
```

新增数据类型时，只需在 [backend/app/db/datasets.py](backend/app/db/datasets.py)
添加一个 `DatasetSpec`（schema、主键、分区粒度），初始化后自动建视图。

### 8.5 扩展方式（新增股票相关数据）

数据库按"改代码不改结构"的思路设计，后续发现新数据时按规模走不同通道：

| 新数据形态 | 存放位置 | 操作 |
| --- | --- | --- |
| 证券的零散/试验性属性（如风险标签、自定义标记） | `securities.extras`（JSON 文本） | 直接写入，无需改表 |
| 证券的结构化慢变属性（概念、指数成分、股东、分类等） | `security_attributes`（当前值）+ `security_attribute_history`（历史版本） | `upsert_security_attributes`，带 `valid_from` 即可保留变更历史 |
| 每日少量指标（新增估值、资金流字段） | `daily_extra.extras`（JSON 文本） | 直接写入，旧字段不变 |
| 成规模的时间序列（龙虎榜、公告、资金流向、财务等） | 新建 Parquet 数据集 | 在 `datasets.py` 加 `DatasetSpec`，初始化自动建视图 |
| 元数据表结构本身要变 | DuckDB 表 | 在 `catalog.py` 增加幂等迁移，并提升 `SCHEMA_VERSION` |

JSON 字段可直接用 DuckDB 查询：

```sql
SELECT symbol, json_extract_string(extras, '$.climate_risk') FROM securities;
SELECT symbol, json_extract_string(attr_value, '$[0]')
FROM security_attributes WHERE attr_key = 'concept';
```

这样新增数据既不会破坏已有表结构，也不会影响已有回测查询。

### 8.6 交易日历库（独立小库）

目录 `data/calendar/`，与行情库、复盘库完全独立，体积很小：

```
data/calendar/
├── market_calendar.parquet          # 全市场交易日（主文件）
└── symbols/
    ├── _index.parquet               # 个股日历汇总
    └── 600519.SH.parquet            # 每只个股一份
```

**只写开盘日**，凡不在表里的日期即视为休市，不存周末/节假日明细，也不预置未来日期。

| 文件 | 用途 | 字段 |
| --- | --- | --- |
| `market_calendar.parquet` | 市场交易日，串行 | `market, trade_date, seq, prev_trade_date, next_trade_date, source, updated_at` |
| `symbols/<代码>.parquet` | 个股逐日开盘信息 | `symbol, trade_date, is_open, event, note, source, updated_at` |
| `symbols/_index.parquet` | 个股汇总 | `symbol, name, list_date, delist_date, last_trade_date, is_st, is_quit, st_start_date, market_days, suspension_days, source, updated_at` |
| `symbols/symbol_states.parquet` | 个股状态观测日志（只在状态变化时追加） | `symbol, observed_on, name, is_st, is_quit, source, updated_at` |

`event` 取值：`listing`（首个交易日）、`suspended`（一段缺K线的首日）、`resume`（复牌首日）、
`st`（首次观测到 ST）、`st_end`（观测到取消 ST）、`delist`（退市）。

ST / 退市的取数边界（TQ 限制，代码里已按实际情况处理）：

- TQ 只给**当前** `IsSTGP`/`IsQuitGP` 快照，没有历史 ST 起止日，因此 `st_start_date` 是"首次观测日"，
  `symbol_states.parquet` 用于逐次对比、状态翻转时留痕，时间越久记录越完整；
- 退市日取该股最后一根日K；若 TQ 客户端已不保留该退市股（无基础信息、无K线），构建会明确报错，
  不会伪造日期。

个股日历按市场交易日展开：市场开盘而该股无 K 线即 `is_open=false`；首行是上市日，
末行是最后交易日或退市日。个股上市晚于市场起点时，从自己的上市日开始，不补历史空行。

数据来源：通达信 TQ 的 `get_trading_dates`（市场）与个股日 K + `get_stock_info` 的
`IsSTGP/IsQuitGP`（个股）。TQ 日 K 最早提供到 2000-01-04，早于此的证券上市日会被截断到
2000-01-04（如 000001.SZ），属已知限制。

读取示例：

```python
from app.db import CalendarStore

cal = CalendarStore()                                  # data/calendar/
cal.is_trading_day("2026-12-12")                       # False
cal.next_trading_day("2026-12-11")                     # 2026-12-14
cal.prev_trading_day("2026-12-14")                     # 2026-12-11
cal.symbol_calendar("600519.SH", "2026-12-01")         # 逐日开盘信息
cal.symbol_summaries("600519.SH")                      # 上市日/停牌天数等
```

构建命令（市场日历 + 库内已有日K的个股，或指定个股）：

```powershell
cd backend
python -m app.db.init_calendar
python -m app.db.init_calendar 600519.SH
```

---

### 8.7 下载程序与校验程序

两个固定入口放在项目根目录，双击即用（内部只做 `python -m app.tasks.*`，不需再想命令）：

| 入口 | 作用 | 代码 |
| --- | --- | --- |
| `下载行情数据.bat` | 历史全量 + 每日增量下载 | `backend/app/tasks/download.py` → `app/services/download_service.py` |
| `校验行情数据.bat` | 完整性 / 价格 / 双份一致性 / 未完成标记核对 | `backend/app/tasks/verify.py` → `app/services/verify_service.py` |

**下载规则**

- 日/周/月 K：库里没有的证券从 2000-01-04（TQ 最早可见）全量拉取；已有的只从"库内最后一根 K 线"那天起补，不重复下载历史。
- 分钟 K / 分时：从最后一次入库日期起补（断档自动回补）；完全没有的按 `--days`（默认 3）窗口回补。
- 每根 K 线入库字段：开、高、低、收、前收、成交量（股）、成交额（元）、成交笔数、均价；分时：时间点、价格、量、额。
- 写入走 `MarketStore`（by_symbol + by_date 双份），`replace` 模式按主键去重并按时间升序合并，所以补历史空洞不会打乱时间顺序。
- **盘中标态**：当天数据必然不完整，写入后在该数据集当天记 `partial`；收盘后（15:00 之后）再运行一次，会从当天补齐并把状态改为 `complete`。状态存在 `data/market/_status/days.parquet`。

常用参数（bat 后可直接跟）：

```powershell
python -m app.tasks.download --limit 50            # 试跑前 50 只
python -m app.tasks.download --timeframes 1d,1m    # 只下某几个周期
python -m app.tasks.download --no-today            # 今天先不下
python -m app.tasks.verify --days 20               # 核对最近 20 个交易日
```

**校验内容**

1. 双份冗余一致性：`by_symbol` 与 `by_date` 两份数据逐行比对（EXCEPT 双向），必须完全一致；
2. 价格/量额合理性：`high ≥ max(open,close)`、`low ≤ min(open,close)`、`high ≥ low`、价格为正、量额非负，主键（symbol+ts）不重复；
3. 全市场覆盖：按日核对已入库证券数，并与 TQ 全部 A 股列表比对缺哪些；
4. 停牌/平盘核查：分钟数据全天成交量为 0 或价格不动 → 提示疑似停牌；
5. 未完成标记核对：检查是否残留 `partial`（收盘后应重跑下载补全）。

「数据维护」页也提供同名按钮：`下载行情` / `校验行情`，点击后在后台子进程运行同一条命令（`app/services/task_runner.py`），页面每 2 秒轮询 `/api/v1/data/job` 显示运行状态与输出尾部；同一时间只允许一个任务，TQ 不可用时按钮置灰。
接口：`POST /api/v1/data/download`、`POST /api/v1/data/verify?days=5`、`GET /api/v1/data/job`。
