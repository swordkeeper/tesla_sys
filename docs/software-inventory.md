# 软件安装清单

> 记录本项目涉及的**系统级软件/工具**：名称、版本、安装方式、顺序、位置、用途。
> 规则：**凡新增、升级、卸载软件，必须在下表追加一行**，并在 [依赖清单](dependencies.md) / [数据源登记](data-sources.md) 中同步相关内容。
> 最后更新：2026-12-11

---

## 1. 安装顺序与版本

按实际发生顺序记录（同一天内的顺序即执行顺序）：

| # | 名称 | 版本 | 安装方式 / 来源 | 安装位置 | 用途 | 安装者 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Git | 2.56.1.windows.2 | 本机已存在 | — | 版本控制、推送 GitHub | 用户（原有） |
| 2 | Node.js | v26.15.0 | 本机已存在（Trae 内置二进制） | `c:\Users\CR\.trae-cn\binaries\node\versions\26.15.0` | 前端运行时 | 用户（原有） |
| 3 | npm | 11.21.3 | 随 Node.js 提供 | 同上 | 前端包管理 | 用户（原有） |
| 4 | winget | 1.30.320 | Windows 自带 | `C:\Users\CR\AppData\Local\Microsoft\WindowsApps` | 安装 Miniconda 的包管理器 | 系统 |
| 5 | Miniconda3 | py314_26.10.0-0（conda 26.10.0） | `winget install --id Anaconda.Miniconda3 --scope user --silent` | `C:\Users\CR\miniconda3` | 管理 Python 版本与虚拟环境 | 智能体 |
| 6 | conda 环境 `tesla` | Python 3.11.18 | `conda create -n tesla python=3.11 pip -y` | `C:\Users\CR\miniconda3\envs\tesla` | 项目专用 Python 环境 | 智能体 |
| 7 | 通达信金融终端64 | 7.73 | 用户本机已安装 | `D:\tdx`（配置项 `TESLA_TDX_HOME`） | TQ 数据接口（`PYPlugins\TPythClient.dll`）提供行情/财务数据；需客户端启动并登录；所有用到通达信的程序统一从配置读取此位置 | 用户（原有） |
| 8 | Node.js（便携版） | v20.18.1 | 官网 zip 解压（nodejs.org/dist/v20.18.1/node-v20.18.1-win-x64.zip） | `C:\Users\Administrator\node-portable\node-v20.18.1-win-x64` | 前端构建（含 npm 11.6.2），用于 `npm run build` 生成 `frontend/dist` | 智能体 |

> 说明：Miniconda 安装包内置的是 Python 3.14，但**项目实际使用独立的 3.11.18 环境**，与安装包自带版本互不影响。

---

## 2. 校验命令

```powershell
git --version
node --version; npm --version
& "C:\Users\CR\miniconda3\Scripts\conda.exe" --version
& "C:\Users\CR\miniconda3\Scripts\conda.exe" run -n tesla python --version
```

---

## 3. 登记模板（新增软件时复制）

| # | 名称 | 版本 | 安装方式 / 来源 | 安装位置 | 用途 | 安装者 |
| --- | --- | --- | --- | --- | --- | --- |
| N | `<名称>` | `<版本>` | `<winget/官网/conda…>` | `<路径>` | `<为什么需要>` | 用户 / 智能体 |

---

## 4. 变更记录

| 日期 | 操作 | 内容 | 原因 |
| --- | --- | --- | --- |
| 2026-12-10 | 安装 | Miniconda3 py314_26.10.0-0（user 范围） | 用户要求用 conda 管理 Python 版本与虚拟环境 |
| 2026-12-10 | 创建环境 | `tesla` / Python 3.11.18 | 后端运行环境，锁定 3.11 保证兼容性 |
| 2026-12-11 | 创建环境 | 在新机器（Anaconda 25.5.1，位置 `E:\anaconda3`）重建 `tesla` / Python 3.11.18 | 克隆仓库后本机无该环境，先跑通后端 |
| 2026-12-11 | 登记 | 通达信金融终端64 7.73（`C:\new_tdx64`，用户原有） | 作为 TQ 数据接口的本机客户端，已用于连通性测试 |
