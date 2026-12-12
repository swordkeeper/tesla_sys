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
| 存储 | 行情：DuckDB（元数据/查询）+ Parquet 数据湖（明细）；复盘记录：本地 Markdown（`backend/data/fupan/`） | 行情列式存储按时间分区；复盘为纯文本，不依赖数据库 |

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
| [backend/app/providers/](backend/app/providers) | 数据源接口与实现（`base.py` / `mock.py`） |
| [backend/app/db/](backend/app/db) | 本地数据库：DuckDB 目录库 + Parquet 数据湖读写 |
| [backend/app/schemas/](backend/app/schemas) | 请求/响应模型 |
| [backend/app/core/config.py](backend/app/core/config.py) | 配置中心，支持 `.env` |
| [backend/data/fupan/](backend/data) | 复盘记录数据目录（纯文本 md，见 5.1；不入版本库） |
| [frontend/src/views/](frontend/src/views) | 页面视图（行情 / 复盘记录） |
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

- 统一前缀 `/api/v1`，由 `TESLA_API_PREFIX` 控制。
- 数据源由 `TESLA_DATA_PROVIDER` 决定，当前仅支持 `mock`；未实现的数据源会显式报错，不静默降级。

### 5.1 复盘记录（问题 / 每日陈述）

- **定位**：记录用户口述的问题与每日行情陈述，**问题只记不答、陈述不总结不点评**，不设专家审核与关键字标注。
- **存储**：纯文本 Markdown，目录 `backend/data/fupan/`：

```
backend/data/fupan/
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
- 单文件目录库 + 纯文件数据湖，全部落在项目 `data/` 下，可直接备份/迁移。

### 8.1 目录与文件

```
data/                                   # 默认由 TESLA_DATA_DIR 覆盖
├── catalog.duckdb                      # 元数据 + 查询视图
└── lake/
    ├── ticks/year=2026/month=12/day=11/part-00000.parquet
    ├── bars_1m/year=2026/month=12/day=11/part-00000.parquet
    ├── bars_5m/...  bars_30m/...
    ├── bars_1d/year=2026/month=12/part-00000.parquet
    ├── bars_1w/...  bars_1mo/...
    └── daily_extra/year=2026/month=12/part-00000.parquet
```

分区粒度按"每日增量重写成本"确定：
- 分钟线/分时按**日**分区，每天只重写当天约 120 万行（全市场），不会动历史；
- 日线/每日指标按**月**分区，每月约 10 万行，重写成本可控；
- 周线/月线数据量小，按**年**分区。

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
- **写入语义**：默认 `replace`，按主键去重后重写受影响分区，重复入库不会产生重复行；
  `append` 仅用于一次性高速导入；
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

### 8.6 交易日历库（独立数据库）

交易日历单独放在 `data/calendar.duckdb`，与行情主库解耦，方便每年更新、单独备份。
**初始为空库，不预置日期**，由用户或后续同步任务动态写入。

表结构：

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `calendar_days` | 逐日日历 | `market, trade_date, year, month, weekday, is_open, day_type, holiday_name, source` |
| `calendar_years` | 按年汇总 | `market, year, coverage_start, coverage_end, trading_days, holiday_days, weekend_days, unknown_days` |

`day_type` 取值：

- `trading`：交易日（`is_open=true`）
- `holiday`：工作日休市/节假日（`is_open=false`）
- `weekend`：周六、周日（`is_open=false`）
- `unknown`：尚未确认的日期（`is_open=NULL`），避免把未来日期误判为休市

写入示例：

```python
from app.db import CalendarStore

cal = CalendarStore()                    # data/calendar.duckdb
cal.upsert_days([
    {"trade_date": "2026-12-11", "is_open": True, "source": "manual"},
    {"trade_date": "2026-12-12", "is_open": False},          # 自动判定 weekend
    {"trade_date": "2026-10-01", "is_open": False, "holiday_name": "国庆节"},
])
```

查询示例：

```python
cal.is_trading_day("2026-12-11")          # True / False / None(未确认)
cal.get_trading_days("2026-01-01", "2026-12-31")
cal.get_non_trading_days("2026-01-01", "2026-12-31")
cal.get_holidays(2026)
cal.get_weekends(2026)
```

初始化命令：

```powershell
cd backend
python -m app.db.calendar_init
```
