# 架构说明 — 股票辅助系统（tesla_sys）

> 本文档描述系统分层、目录职责、接口约定，以及 **Trae 智能体在本项目中的协作方式与可操作范围**。
> 更新日期：2026-12-30

---

## 1. 目标与边界

| 项 | 说明 |
| --- | --- |
| 系统目标 | 为个人研究提供行情浏览、自选股、通达信自定义板块同步和股票数据分析 |
| 当前阶段 | 行情总览和自选股使用模拟行情。实时板块保存通达信自定义板块及独立排序，按需读取涨跌幅、涨速、限价与分钟线 |
| 明确不做（当前） | 用户体系、交易下单 |
| 后续可扩展 | AKShare/Tushare 数据源、指标与策略分析模块、回测引擎 |

---

## 2. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 运行环境 | Miniconda（conda 环境 `tesla`，Python 3.11） | 负责 Python 版本与依赖隔离 |
| 后端 | FastAPI + Uvicorn + Pydantic v2 | 自动生成 `/docs` 交互文档 |
| 前端 | Vue 3 + Vite 6 + TypeScript | 自定义组件、CSS 和 SVG 分时图 |
| 通信 | REST + JSON，开发期 Vite 代理 `/api` | 无跨域配置负担 |
| 存储 | DuckDB（元数据/查询） + Parquet 数据湖（行情明细） | 列式存储、按时间分区，适合大容量与回测 |

---

## 3. 分层架构

```
┌─────────────────────────────────────────────┐
│ 前端 frontend (Vue 3 + TypeScript)           │
│  src/views/StockBoard.vue  ← 总览和自选       │
│  src/views/SectorBoard.vue ← 实时板块         │
│  src/api/client.ts         ← 接口封装(fetch)  │
└───────────────────┬─────────────────────────┘
                    │ HTTP /api/v1（Vite 代理 8000）
┌───────────────────▼─────────────────────────┐
│ 后端 backend (FastAPI)                       │
│  api/v1/endpoints  ← 路由与参数校验           │
│  services          ← 业务逻辑（组装/计算）     │
│  providers         ← 模拟行情、通达信 TQ       │
│  db                ← 数据库读写（DuckDB+Parquet）│
│  schemas           ← Pydantic 数据模型         │
│  core.config       ← 配置（env 前缀 TESLA_）   │
└───────────────────┬─────────────────────────┘
                    │ 当前数据来源与存储
       模拟行情 / 本机通达信 TQ / data/ 下的 JSON 文件
```

**依赖方向单向向下**：endpoints → services → providers/schemas，禁止反向依赖。

---

## 4. 目录职责

| 路径 | 职责 |
| --- | --- |
| [backend/app/main.py](../backend/app/main.py) | 应用工厂、CORS、路由挂载 |
| [backend/app/api/router.py](../backend/app/api/router.py) | v1 路由聚合 |
| [backend/app/api/v1/endpoints/](../backend/app/api/v1/endpoints) | 各资源接口实现 |
| [backend/app/services/](../backend/app/services) | 板块同步、快照持久化、排序校验与报价请求协调 |
| [backend/app/providers/](../backend/app/providers) | 模拟行情及通达信板块和报价适配器 |
| [backend/app/db/](../backend/app/db) | 本地数据库：DuckDB 目录库 + Parquet 数据湖读写 |
| [backend/app/schemas/](../backend/app/schemas) | 请求/响应模型 |
| [backend/app/core/config.py](../backend/app/core/config.py) | 配置中心，支持 `.env` |
| [frontend/src/views/](../frontend/src/views) | 页面视图 |
| [frontend/src/api/client.ts](../frontend/src/api/client.ts) | 后端接口封装与类型定义 |
| [docs/agent-ops/](agent-ops/) | 对话与指令记录（R1） |

---

## 5. 接口约定（v1）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health` | 健康检查，返回应用名/版本/当前数据源 |
| GET | `/api/v1/stocks` | 股票列表（代码、名称、最新价、涨跌幅） |
| GET | `/api/v1/stocks/{symbol}` | 单只股票行情，未找到返回 404 |
| GET | `/api/v1/sectors` | 获取本机快照，无快照返回 204。普通查询支持 ETag。加 `?force=true` 从通达信重读，失败时返回上次内容，无快照则返回 503。 |
| PUT | `/api/v1/sectors/order` | 保存本机完整顺序 `codes`、连续置顶的前缀 `pinned` 和排序锁 `locked`。目录不符、置顶前缀有误或锁定时调整顺序返回 409。 |
| POST | `/api/v1/sectors/quotes` | 按 `symbols` 查询已保存板块内标的。返回涨跌幅百分数、`speed_3m`（3 分钟涨速百分数）、`limits`（涨停 1、跌停 -1，其他省略）、取数时间、盘中状态和下次开盘等待秒数。传 `include_speed: false` 可跳过涨速查询，传 `include_intraday: true` 可在 `intraday` 中取得沪深北标的的分时价格序列。 |

- 统一前缀 `/api/v1`，由 `TESLA_API_PREFIX` 控制。
- `TESLA_DATA_PROVIDER` 只控制 `/stocks` 的行情源，当前支持 `mock`。`/sectors` 独立使用本机通达信和已保存的板块数据。

### 5.1 实时板块

连接步骤与界面图例见[实时板块使用说明](realtime-sectors.md)。在 `backend/.env` 中用 `TESLA_TDX_DIR` 指定可信的本机通达信安装目录，示例见 [.env.example](../backend/.env.example)。修改后重启项目。读取最新目录及涨跌幅时需启动通达信并登录。

[实时板块页](../frontend/src/views/SectorBoard.vue) 优先显示保存的内容。服务器启动、进入该功能、切回浏览器标签和点击“自定义板块”旁的刷新按钮时尝试全量读取。停留期间不轮询目录和成员。响应头 `X-Sector-Updated` 是带时区的上次成功读取时间，`X-Sector-Stale: 1` 表示本次刷新失败，`X-Sector-Unsaved: 1` 表示本次数据未成功落盘。

板块快照 `tdx_sectors.json` 与本机顺序 `tdx_sector_order.json` 分开存放在 `TESLA_DATA_DIR`，两者均不入版本库。按板块代码匹配，首次按来源顺序，以后保留仍存在的板块的相对位置，删除失效项，新板块追加到末尾。左侧可拖动或用 Alt + ↑ / ↓ 排序，排序不修改内容和同步时间。各文件分别通过同目录临时文件替换。

置顶和排序锁随本机顺序保存，旧版文件默认无置顶且未锁定。目录响应头 `X-Sector-Pinned-Count` 给出置顶行数，`X-Sector-Locked` 为 1 表示锁定。新置顶排在第一行，取消后排在普通组首位，拖动和键盘调整均限于组内。锁定后仅允许保持原顺序和置顶项的显式解锁，仍会同步通达信增删。

[涨跌幅](../backend/app/providers/tdx_quotes.py) 与板块刷新独立。境内用通达信交易日历，盘中用最新价，盘后按交易日期核对收盘价，与参考昨收比较。按同一交易日的涨停价和跌停价逐只比对现价或收盘价。仅限价按标的和交易日缓存在内存中，报价与涨跌停状态不写入板块快照。

多板同屏和单板展开在涨跌幅右侧列出「3分钟涨速」。当通达信安装目录下的 `T0002/user.ini` 中 `ZFPeriod=3` 时，直接使用当前标的快照 `Zangsu`，与客户端的「3分钟涨幅%」一致。无法核实周期、快照缺失或数值无效时显示「—」，实际为零显示 0.00%。未展示的板块按批次取行情，切换板块或筛选时优先补齐新展示标的的涨速，盘后也可切换。涨速不参与板块均值和涨跌停判断。

仅单板展开显示[分时简图](../frontend/src/views/StockSparkline.vue)。可视区域及其上下几行按需请求，每批至多 48 个标的，盘中按分钟更新。第 0 点为首根 1 分钟线的开盘价，1 至 120、121 至 240 依次对应 09:31 至 11:30、13:01 至 15:00 的收盘价。与涨跌幅使用同一交易日，空缺和未来时段保留 `null`，不插值。前端按日涨跌方向着色，按当前价格范围绘制 SVG 折线和淡色填充。缺少分时行情时仅简图显示「—」。

[板块统计](../frontend/src/views/useSectorQuotes.ts) 优先查询当前各列，再覆盖整个目录，每批最多 100 个不同标的。交易中的批次约每 5 秒更新，隐藏页面时停止。两种视图均取板块全部有效且不重复的个股百分数的算术平均，搜索不改变统计范围。没有报价显示“—”。目录和列标题的板块名称始终为白字。名称与平均涨跌幅之间以一个圆点表示板块状态。至少 1 只涨停显示黄色，至少 2 只跌停显示绿色，两项同时满足时左黄右绿各半，都未满足时不显示圆点。板块均值和个股涨跌幅保持涨红跌绿。

两种视图内，涨停个股用红字和整行亮黄框，跌停个股用绿字和整行紫框，边框均为 2 像素。其余股票名称为白字且无额外边框。个股与板块统计共用同一份涨跌停状态。以通达信对应标的的同日限价为准，价格比较仅容忍 0.000001 元的浮点尾差。百分比保留两位小数只用于显示和计算均值，不能据此判断封板。

[接口](../backend/app/api/v1/endpoints/sectors.py) 通过 [服务](../backend/app/services/sector_service.py) 串行调用 [通达信适配器](../backend/app/providers/tdx_sectors.py)。保留空板块，不扫描孤立文件，不写回通达信，不混入浏览器自选股、系统板块或模拟报价。

---

## 6. 本地运行

日常启动请双击 [启动主程序.bat](../启动主程序.bat)。脚本尝试构建前端，启动 FastAPI 并打开[本机页面](http://127.0.0.1:8000/)。FastAPI 从 `frontend/dist` 提供静态文件。如果构建失败且已有旧产物，脚本会警告并沿用旧版本。新界面没有生效时请检查构建输出。

### 开发调试

只有在需要前端热更新或后端自动重载时才使用下面的命令。先关闭占用 8000 端口的启动窗口。两个终端均从项目根目录开始。

后端终端

```powershell
conda activate tesla
Set-Location backend
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

前端终端

```powershell
Set-Location frontend
npm.cmd run dev
```

打开[开发页面](http://localhost:5173/)。[Vite 配置](../frontend/vite.config.ts)会把 `/api` 请求转发到本机 8000 端口。测试和构建命令见[项目首页](../README.md#验证与开发)。

---

## 7. Trae 智能体协作约定

### 7.1 沟通记录
用户的每条需求/指令与智能体的处理过程，按 `CONV-YYYYMMDD-NNN` 逐条追加到 `docs/agent-ops/log/<日期>.md`，规则见 [AGENTS.md](../AGENTS.md) 的 R1。这是本项目最基本的制度，不因任务简单而省略。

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

新增数据类型时，只需在 [backend/app/db/datasets.py](../backend/app/db/datasets.py)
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
