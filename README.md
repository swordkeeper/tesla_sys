# 股票辅助系统（tesla_sys）

用 Python 辅助完成：股票数据获取 → 分析 → 数据存档。当前为前后端骨架阶段，行情使用 mock 占位数据。

## 技术栈

- 后端：FastAPI + Uvicorn + Pydantic v2（Python 3.11，conda 环境 `tesla`）
- 前端：Vue 3 + Vite + TypeScript + Element Plus

## 快速开始

双击项目根目录的 **启动主程序.bat**：会自动构建前端、启动后端并打开浏览器。

- 应用地址：http://127.0.0.1:8000（后端同时托管前端页面）
- 接口文档：http://127.0.0.1:8000/docs
- 关闭启动窗口即停止应用

## 开发调试（可选）

```powershell
conda activate tesla
cd backend; uvicorn app.main:app --reload --port 8000   # http://127.0.0.1:8000/docs

cd frontend; npm run dev                                 # 热更新 http://localhost:5173
```

## 文档

- 智能体规则入口：[AGENTS.md](AGENTS.md)
- 架构与智能体协作范围：[docs/architecture.md](docs/architecture.md)
- 软件安装清单（版本/顺序/用途）：[docs/software-inventory.md](docs/software-inventory.md)
- Python / npm 依赖清单：[docs/dependencies.md](docs/dependencies.md)
- 数据源与外部资源登记：[docs/data-sources.md](docs/data-sources.md)
- 对话与指令记录：[docs/agent-ops](docs/agent-ops/README.md)
