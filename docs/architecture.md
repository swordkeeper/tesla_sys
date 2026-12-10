# 架构说明 — 股票辅助系统（tesla_sys）

> 本文档描述系统分层、目录职责、接口约定，以及 **Trae 智能体在本项目中的协作方式与可操作范围**。
> 更新日期：2026-12-10

---

## 1. 目标与边界

| 项 | 说明 |
| --- | --- |
| 系统目标 | 辅助用户获取股票数据 → 分析 → 存档，最终形成个人可用的研究工具 |
| 当前阶段 | 前后端骨架已跑通，行情使用 **mock 占位数据** |
| 明确不做（当前） | 数据库、真实行情源、用户体系、交易下单 |
| 后续可扩展 | AKShare/Tushare 数据源、数据库持久化、指标与策略分析模块 |

---

## 2. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 运行环境 | Miniconda（conda 环境 `tesla`，Python 3.11） | 负责 Python 版本与依赖隔离 |
| 后端 | FastAPI + Uvicorn + Pydantic v2 | 自动生成 `/docs` 交互文档 |
| 前端 | Vue 3 + Vite 6 + TypeScript + Element Plus | 数据面板类界面 |
| 通信 | REST + JSON，开发期 Vite 代理 `/api` | 无跨域配置负担 |
| 存储 | 暂无（按要求先不建库） | 数据源以接口抽象，便于后续替换 |

---

## 3. 分层架构

```
┌─────────────────────────────────────────────┐
│ 前端 frontend (Vue3 + Element Plus)          │
│  src/views/StockBoard.vue  ← 页面/交互        │
│  src/api/client.ts         ← 接口封装(fetch)  │
└───────────────────┬─────────────────────────┘
                    │ HTTP /api/v1（Vite 代理 8000）
┌───────────────────▼─────────────────────────┐
│ 后端 backend (FastAPI)                       │
│  api/v1/endpoints  ← 路由与参数校验           │
│  services          ← 业务逻辑（组装/计算）     │
│  providers         ← 数据源抽象 + 实现         │
│  schemas           ← Pydantic 数据模型         │
│  core.config       ← 配置（env 前缀 TESLA_）   │
└───────────────────┬─────────────────────────┘
                    │ 未来：外部行情 API / 数据库
              （mock / akshare / tushare）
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
| [backend/app/schemas/](backend/app/schemas) | 请求/响应模型 |
| [backend/app/core/config.py](backend/app/core/config.py) | 配置中心，支持 `.env` |
| [frontend/src/views/](frontend/src/views) | 页面视图 |
| [frontend/src/api/client.ts](frontend/src/api/client.ts) | 后端接口封装与类型定义 |
| [docs/agent-ops/](docs/agent-ops) | 对话与指令记录（R1） |

---

## 5. 接口约定（v1）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health` | 健康检查，返回应用名/版本/当前数据源 |
| GET | `/api/v1/stocks` | 股票列表（代码、名称、最新价、涨跌幅） |
| GET | `/api/v1/stocks/{symbol}` | 单只股票行情，未找到返回 404 |

- 统一前缀 `/api/v1`，由 `TESLA_API_PREFIX` 控制。
- 数据源由 `TESLA_DATA_PROVIDER` 决定，当前仅支持 `mock`；未实现的数据源会显式报错，不静默降级。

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
