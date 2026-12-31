# 依赖清单（Python / npm）

> 记录本项目安装的**语言级依赖包**：包名、版本、直接/传递、用途。
> 规则：安装、升级、移除任何包，都必须更新本文件对应表格与「变更记录」。
> 最后更新：2026-12-31｜环境：conda `tesla`（Python 3.11.18）

---

## 1. Python 依赖

安装命令：`conda run -n tesla python -m pip install -r backend/requirements.txt`
声明文件：[backend/requirements.txt](../backend/requirements.txt)、[environment.yml](../environment.yml)

### 1.1 直接依赖（写在 requirements.txt）

| 包 | 版本 | 用途 |
| --- | --- | --- |
| fastapi | 0.167.0 | Web 框架，提供 REST 接口与自动 `/docs` 文档 |
| uvicorn | 0.56.0 | ASGI 服务器，运行 FastAPI（`[standard]` 含性能扩展） |
| pydantic-settings | 2.16.4 | 配置管理，从环境变量 / `.env` 读取 `TESLA_*` |
| duckdb | 2.0.1 | 嵌入式列式数据库：元数据表 + 直接查询 Parquet 数据湖 |
| pyarrow | 26.0.1 | Arrow / Parquet 读写，数据库表结构与文件读写底层 |
| numpy | 2.4.6 | 数值计算；通达信 TQ 接口依赖 |
| pandas | 3.1.2 | DataFrame；通达信 TQ 接口返回结构依赖 |

### 1.2 传递依赖（自动安装，勿手动改）

| 包 | 版本 | 用途 |
| --- | --- | --- |
| starlette | 1.10.0 | FastAPI 底层 ASGI 框架 |
| pydantic | 2.14.4 | 数据校验与序列化 |
| pydantic_core | 2.50.5 | pydantic 的 Rust 核心 |
| annotated-types | 0.8.0 | pydantic 注解类型支持 |
| annotated-doc | 0.0.7 | pydantic 文档字符串注解支持 |
| typing_extensions | 4.16.0 | 新版本类型特性兼容层 |
| typing-inspection | 0.4.5 | 类型内省工具 |
| anyio | 4.16.0 | 异步后端抽象 |
| h11 | 0.16.0 | HTTP/1.1 协议实现 |
| httptools | 0.9.0 | 高性能 HTTP 解析（uvicorn standard 扩展） |
| watchfiles | 1.3.0 | 文件变更监听，支持 `--reload` |
| websockets | 17.4 | WebSocket 支持 |
| PyYAML | 6.0.4 | uvicorn 配置读取 |
| click | 8.5.1 | uvicorn 命令行解析 |
| idna | 3.22 | 国际化域名编码 |
| python-dotenv | 1.2.4 | `.env` 文件解析（pydantic-settings 使用） |
| packaging | 26.3 | 版本号解析 |
| opentelemetry-api | 1.46.1 | 可观测性 API（uvicorn 依赖） |
| python-dateutil | 4.0.0 | 日期解析（pandas 依赖） |
| tzdata | 2026.6 | 时区数据（pandas 依赖） |

> 以 `conda run -n tesla python -m pip freeze` 输出为准。

### 1.3 客户端自带的 Python 模块

| 模块 | 实测版本 | 类型 | 用途 |
| --- | --- | --- | --- |
| tqserver | 1.3.4 | 实时板块、行情总览直接依赖，随本机通达信提供 | 从 `TESLA_TDX_DIR/PYPlugins/sys` 加载，使用独立 TdxAiData 服务获取快照和分时。缺少授权则暂停。 |
| tqcenter | 1.3.4 | 通达信自带 | 实时板块仅在用户确认后调用 `del_user_block` 移除一只成员。原数据维护及通达信关联功能按需使用。 |
| tdxpy | 0.2.7 | 仅用于独立连接评估，不是运行依赖 | 通过 tesla 环境的 pip 安装到本机数据目录的 `python-packages`，复用已有 pandas。无有效行情，未用于项目服务。 |
| sqlite3 | SQLite 3.55.0 | Python 标准库，直接使用 | 在 `TESLA_DATA_DIR/sector_tags.sqlite3` 保存股票标签，不需要额外安装。 |

---

## 2. 前端依赖

安装命令：`cd frontend; npm install`
声明文件：[frontend/package.json](../frontend/package.json)，锁定版本见 `package-lock.json`

### 2.1 直接依赖

| 包 | 版本 | 类型 | 用途 |
| --- | --- | --- | --- |
| vue | 3.5.47 | 运行时 | 前端框架 |
| element-plus | 2.14.9 | 运行时 | 复盘记录和数据维护页面按需使用 ElMessage 与消息样式 |
| vite | 6.4.6 | 开发 | 开发服务器与构建工具 |
| @vitejs/plugin-vue | 5.2.4 | 开发 | Vite 的 Vue 单文件组件支持 |
| typescript | 5.7.3 | 开发 | 类型检查 |
| vue-tsc | 2.2.12 | 开发 | Vue 单文件组件的类型检查 |

### 2.2 关键传递依赖

| 包 | 版本 | 用途 |
| --- | --- | --- |
| esbuild | 0.25.12 | Vite 依赖的极速打包/转译器 |
| rollup | 4.70.2 | 生产构建打包器 |

> 完整传递依赖以 `npm ls --all` 或 `package-lock.json` 为准。

---

## 3. 已知问题与处理

| 日期 | 问题 | 处理 |
| --- | --- | --- |
| 2026-12-10 | `npm install` 提示 `esbuild` 的 postinstall 未执行（allowScripts 策略） | 实测构建正常，暂不处理；若构建报 esbuild 二进制缺失，再执行 `npm install-scripts approve esbuild` |
| 2026-12-11 | 新机器上 `npm` / `node` 不在 PATH，`npm run build` 报 `"node" is not recognized` | 执行前先把 Node 目录加入 PATH：`$env:PATH = "c:\Users\Administrator\.trae-cn\sdks\versions\node\current;$env:PATH"` |

---

## 4. 变更记录

| 日期 | 操作 | 内容 | 原因 |
| --- | --- | --- | --- |
| 2026-12-10 | 安装 | Python：fastapi/uvicorn/pydantic-settings 及其传递依赖 | 后端骨架 |
| 2026-12-10 | 安装 | npm：vue/element-plus/vite/typescript/vue-tsc/@vitejs/plugin-vue | 前端骨架 |
| 2026-12-11 | 重装 | 新机器 `frontend` 执行 `npm install`（71 个包，版本取自 `package-lock.json`，与上表一致） | 克隆仓库后还原前端依赖 |
| 2026-12-11 | 安装 | 新机器 `tesla` 环境安装 `backend/requirements.txt`：fastapi 0.167.0、uvicorn 0.56.0、pydantic 2.14.4、pydantic-settings 2.16.4、starlette 1.10.0、idna 3.22（其余同上表） | 运行后端服务 |
| 2026-12-11 | 安装 | Python：duckdb 2.0.1、pyarrow 26.0.1 | 本地行情数据库（DuckDB + Parquet 数据湖） |
| 2026-12-11 | 安装 | Python：numpy 2.4.6、pandas 3.1.2（及 python-dateutil 4.0.0、tzdata 2026.6） | 通达信 TQ 接口依赖（tqcenter 导入即需要） |
| 2026-12-14 | 复核 | 重装 duckdb 2.0.1、pyarrow 26.0.1、numpy 2.4.6、pandas 3.1.2（版本与上表一致）；临时安装的 requests 2.34.2 及其传递依赖（certifi/urllib3/charset_normalizer）已卸载 | 本地数据库与 TQ 取数需要；TQ 为唯一数据源后不再需要 HTTP 客户端 |
| 2026-12-30 | 登记 | 本机通达信自带 tqcenter 1.0.16，未安装新包 | 实时板块目录及成员读取 |
| 2026-12-30 | 用途更新 | 沿用现有 tqcenter 1.0.16 和时区数据，无安装变动 | 板块涨跌幅、交易日与分时段更新 |
| 2026-12-30 | 用途更新 | 使用现有 tqcenter 1.0.16 的批量报价和当日限价接口，无安装变动 | 全目录板块均值及涨跌停标记 |
| 2026-12-30 | 用途更新 | 复用现有 tqcenter 1.0.16 的快照字段 `Zangsu`，无安装变动 | 实时板块个股 3 分钟涨速 |
| 2026-12-30 | 用途更新 | 复用现有 tqcenter 1.0.16 读取 1 分钟线，前端使用原生 SVG，无安装变动 | 单板展开的分时简图 |
| 2026-12-31 | 合并 | 保留复盘记录与数据维护页已有的 Element Plus 消息组件 | 无新增依赖 |
| 2026-12-31 | 本机核验 | 通达信自带 tqcenter 1.3.4，Python 标准库 sqlite3 使用 SQLite 3.55.0，未安装或升级软件 | 指数、集合竞价、板块成员移除和标签存储 |
| 2026-12-31 | 评估并调整 | 使用自带的 tqserver 1.3.4。tesla 包目录拒绝写入后，在外部数据目录用 pip --target --no-deps 安装 tdxpy 0.2.7 仅用于评估 | 解除网页自动取价对桌面客户端的依赖，未向系统或用户全局环境安装包 |
