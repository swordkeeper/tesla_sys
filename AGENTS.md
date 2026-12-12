# AGENTS.md — tesla_sys 项目智能体规则

> 本文件是本项目**唯一的智能体入口规则**。任何 AI 助手 / 智能体在本项目内开始工作前，必须先完整阅读本文件。
> 规则优先级：用户本次明确指令 > 本文件 > 通用最佳实践。
> 最后更新：2026-12-10

---

## 1. 项目概览

| 项 | 内容 |
| --- | --- |
| 项目名 | 股票辅助系统（仓库名 `tesla_sys`） |
| 项目定位 | 用 Python 辅助用户完成：股票数据获取 → 分析 → 数据存档 |
| 远端仓库 | https://github.com/swordkeeper/tesla_sys.git |
| 主分支 | `main`（已建立上游跟踪 `origin/main`） |
| 提交身份 | `swordkeeper <swordkeeper@users.noreply.github.com>`（仅仓库级配置） |
| 运行环境 | Windows / PowerShell 5；Miniconda，conda 环境 `tesla`（Python 3.11） |
| 技术栈 | 后端 FastAPI；前端 Vue 3 + Vite + TypeScript + Element Plus |
| 当前阶段 | 前后端骨架已跑通（mock 行情）；本地数据库框架已建立（DuckDB + Parquet，暂无真实数据） |
| 项目根目录 | `c:\projects\tesla_sys` |
| 架构文档 | [docs/architecture.md](docs/architecture.md) |

---

## 2. 目录结构约定

```
tesla_sys/
├── AGENTS.md                    # 智能体规则入口（本文件）
├── README.md                    # 项目简介与导航
├── environment.yml              # conda 环境定义（环境名 tesla）
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 应用入口
│   │   ├── core/config.py       # 配置（env 前缀 TESLA_）
│   │   ├── api/v1/endpoints/    # 接口：health、stocks
│   │   ├── services/            # 业务逻辑
│   │   ├── providers/           # 数据源抽象 + mock 实现
│   │   ├── db/                  # 本地数据库（DuckDB 目录库 + Parquet 数据湖）
│   │   └── schemas/             # Pydantic 模型
│   ├── requirements.txt
│   └── .env.example
├── data/                        # 本地数据库与行情数据（不入版本库）
│   ├── catalog.duckdb           # 元数据/查询视图
│   ├── calendar.duckdb          # 交易日历（独立空库，动态写入）
│   └── lake/                    # Parquet 数据湖（按时间分区）
├── frontend/
│   ├── src/views/StockBoard.vue # 行情面板
│   ├── src/api/client.ts        # 接口封装
│   ├── vite.config.ts           # 开发代理 /api → 8000
│   └── package.json
└── docs/
    ├── architecture.md          # 架构 + 智能体协作范围
    ├── software-inventory.md    # 软件安装清单（版本/顺序/用途）
    ├── dependencies.md          # Python 包 / npm 包清单
    ├── data-sources.md          # 数据源与外部资源登记
    └── agent-ops/               # 对话与指令记录
        ├── README.md
        └── log/YYYY-MM-DD.md
```

### 文档索引

| 文档 | 作用 | 何时更新 |
| --- | --- | --- |
| [AGENTS.md](AGENTS.md) | 规则总纲 | 规则变更时 |
| [docs/architecture.md](docs/architecture.md) | 分层、接口、协作边界 | 架构调整时 |
| [docs/software-inventory.md](docs/software-inventory.md) | 装了哪些软件、什么版本、什么顺序 | 每次安装/升级/卸载 |
| [docs/dependencies.md](docs/dependencies.md) | Python / npm 依赖明细 | 每次装包/升级/移除 |
| [docs/data-sources.md](docs/data-sources.md) | 数据源与外部资源链接 | 每次新增或评估数据源 |
| [docs/agent-ops/log/](docs/agent-ops/log) | 逐条对话与指令记录 | 每次用户发言 |

**依赖方向**：endpoints → services → providers / schemas，禁止反向依赖。新增数据源只加 `providers/` 实现，不动上层。

---

## 3. 最高优先级规则

### R1 全量对话与指令记录（不可跳过）

本项目的基本要求：**用户的每一条消息、需求、指令，以及智能体给出的解答与执行结果，都必须留档，一条都不能少。**

- **粒度**：用户每发送一条消息 = 日志中的一条记录（`CONV-YYYYMMDD-NNN`）。
- **位置**：写入 `docs/agent-ops/log/<当天日期 YYYY-MM-DD>.md`。
- **方式**：**追加**，禁止覆盖或改写历史条目。
- **时机**：在向用户给出最终回复之前完成写入；若任务未完成，先写“进行中”，完成后再补“结果”。
- **忠实**：用户指令中的命令、路径、参数按原文记录（必要时用代码块），不得转述曲解。
- **完整性**：必须同时记录“用户说了什么”和“智能体怎么解决/为什么这样解决”。
- **失败也要记**：失败、报错、被用户否决的方案，连同原因一并记录。
- **不可推脱**：即使任务很小（如一句 `git init`）也必须记录；不得以“太简单”为由省略。

### R2 先读后改
修改任何文件前先读取其内容；不确定项目结构时先搜索确认，禁止凭空假设。

### R3 未经授权不提交、不推送
`git commit` / `git push` / `git reset --hard` 等操作，必须由用户明确指示后才执行；智能体不得自行提交。

### R4 最小改动
只做用户要求的事。不顺手重构、不添加未要求的配置、不创建多余文档或抽象。

### R5 文件引用统一用链接
对话中提及文件时使用 `file:///绝对路径` 链接（或 Markdown 相对链接写入文档），不要只写裸路径。

### R6 敏感信息不落盘
凭据、Token、密码一律不得写入仓库文件或日志。日志中出现敏感值时必须脱敏为 `***`。

### R7 规则自检
每次回复用户前自检：本次是否已按 R1 写入日志？本次是否越权提交？本次是否超出用户要求范围？本次若有安装/下载/新资源，是否已按 R8 登记？

### R8 资源与依赖全量登记
**凡进入项目的“新东西”都必须落账**，不论大小、不论是否由智能体亲手安装：

| 类型 | 登记文件 | 必须记录 |
| --- | --- | --- |
| 系统软件 / 工具（安装、升级、卸载） | `docs/software-inventory.md` | 名称、版本、安装方式、顺序、位置、用途 |
| Python 包 / npm 包 | `docs/dependencies.md` | 包名、版本、直接/传递、用途 |
| 数据源 / 外部资源 / 参考链接 | `docs/data-sources.md` | 名称、链接、许可、获取方式、状态、接入位置 |

- 执行安装/下载动作的同一轮任务内完成登记，不得事后补记（补记需标注 `补录`）。
- Token、密钥只登记环境变量名，不登记值（与 R6 一致）。
- 三个文件均需维护「变更记录」表，按日期追加。

---

## 4. 日志条目模板（必须遵守）

```markdown
## CONV-YYYYMMDD-NNN｜<一句话标题>

- **日期**：YYYY-MM-DD
- **用户指令（原文）**：
  ```
  <用户原话/命令，逐字保留>
  ```
- **意图理解**：<智能体对该指令的理解>
- **处理方案**：<选择的方案及理由；被否决的方案也算>
- **执行动作**：
  - `<工具/命令>` → <关键输出摘要>
- **结果**：成功 / 部分成功 / 失败 / 进行中 / 待用户确认
- **证据**：<命令输出、提交号、验证方式>
- **变更文件**：<新增/修改的文件列表>
- **遗留问题 / 下一步**：<待办或未解决项>
```

---

## 5. 标准工作流程

1. **读取**：`AGENTS.md` → 当天日志 `docs/agent-ops/log/<今天>.md` → 相关代码。
2. **执行**：按 R2/R4 最小必要地操作，记录关键命令与输出；若涉及安装软件、装包、下载资源、接入数据源，**同一轮内按 R8 登记**。
3. **写日志**：按第 4 节模板追加当日条目，编号顺延。
4. **回复**：向用户报告结果，并说明本次记录编号，便于追溯。

---

## 6. 记录维护

- 当日文件不存在则新建，并在文件顶部维护“条目索引”表。
- 跨天不合并、不改写；历史文件只读。
- 若发现漏记，立即补登并标注 `补录`。
- 记录体系说明与示例见 [docs/agent-ops/README.md](docs/agent-ops/README.md)。

---

## 7. 启动与常用命令

### 7.1 启动入口（唯一）

**双击项目根目录的 [启动主程序.bat](启动主程序.bat)。**

脚本会自动：构建前端 → 启动后端（同时托管 `frontend/dist` 页面）→ 打开浏览器 `http://127.0.0.1:8000`。关闭那个窗口即停止整个应用。

> 规则：**今后任何“启动 / 运行这个项目”的请求，一律走这个入口**，不另起服务、不换端口、不要求用户手动敲多条命令。

### 7.2 开发者命令（仅调试用，非入口）

```powershell
conda activate tesla                      # conda 环境 tesla（本机位于 E:\anaconda3）

cd backend
uvicorn app.main:app --reload --port 8000 # 后端；文档 http://127.0.0.1:8000/docs

cd frontend
npm run dev                               # 前端热更新 http://localhost:5173
npm run build                             # 类型检查 + 生产构建（产出 frontend/dist）
```

---

## 8. 智能体可操作范围

**允许**：读写 `backend/`、`frontend/`、`docs/`；追加当日日志；启停本地服务、安装依赖、构建；在 conda 环境 `tesla` 内安装 Python 包。

**需授权**：`git commit` / `git push` / 回滚（R3）；创建数据库、接入真实行情源；删除文件或重命名目录；系统级安装与全局环境变量。

**禁止**：写入任何密钥/凭据（R6）；改写历史日志条目；绕过用户直接改远端仓库。

完整对照表见 [docs/architecture.md](docs/architecture.md) 第 7 节。
