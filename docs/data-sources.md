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

> 接入时需新增 `backend/app/providers/<name>.py` 实现 `MarketDataProvider` 接口，并在本表把状态改为「已启用」。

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
| 2026-12-12 | 登记 | fupan_sys 本地历史数据（14 条问题 + 1 条每日陈述）已迁入 `backend/data/fupan.db` |
| 2026-12-12 | 变更 | 复盘记录改为纯文本存储：`backend/data/fupan/问题清单/` 与 `backend/data/fupan/每日陈述/YYYY/YYYY-MM.md`，`fupan.db` 已导出后删除 |
