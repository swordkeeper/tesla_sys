# 股票辅助系统（tesla_sys）

在 Windows 上查看本机通达信的自定义板块。工作台默认使用深色外观，可以并排比较多个板块，也可以展开单个板块查看个股分时。

## 日常使用

1. 要同步板块，请先打开通达信并登录。
2. 双击项目根目录的 [启动主程序.bat](启动主程序.bat)。脚本会构建前端、启动本机服务并打开浏览器。关闭启动窗口即可停止服务。
3. 进入 [实时板块](http://127.0.0.1:8000/#sectors)，点左侧板块名切换内容，点右侧列标题展开分时简图。

| 页面 | 可以做什么 | 数据来源 |
| --- | --- | --- |
| [行情总览](http://127.0.0.1:8000/#overview) | 浏览指数走势、涨跌分布和排行，回放模拟分时 | 模拟行情 |
| [自选股](http://127.0.0.1:8000/#watchlist) | 点击股票前的星标添加或移除自选 | 模拟行情，自选列表保存在当前浏览器 |
| [实时板块](http://127.0.0.1:8000/#sectors) | 查看板块均值、涨跌停、3 分钟涨速和分时简图 | 本机通达信，仅读取自定义板块 |

**第一次使用实时板块**，请先按[通达信配置与使用说明](docs/realtime-sectors.md)设置安装目录。同步成功后，即使通达信已关闭，仍可查看上次保存的板块和成员。查看最新行情需要客户端在线。

## 首次部署

准备好 Conda、Node.js 和 npm。在新检出的项目根目录打开 PowerShell，按 [environment.yml](environment.yml) 创建 Python 3.11 环境，按 [前端锁文件](frontend/package-lock.json) 安装依赖。

```powershell
conda env create --file environment.yml
npm.cmd ci --prefix frontend
```

已有 `tesla` 环境时，跳过环境创建，可用 `conda run -n tesla python -m pip install -r backend/requirements.txt` 补齐 Python 依赖。启动脚本在 `E:\anaconda3`、`%USERPROFILE%\miniconda3` 和 `%USERPROFILE%\anaconda3` 下查找 `envs\tesla\python.exe`。日常查看板块无需初始化数据库。

## 验证与开发

本地服务运行后可打开[健康检查](http://127.0.0.1:8000/api/v1/health)和[接口文档](http://127.0.0.1:8000/docs)。健康检查中的 `provider` 对应行情总览。通达信是否同步成功，请看实时板块顶部的状态和上次读取时间。

在项目根目录执行以下检查。后端测试使用临时目录和模拟的通达信响应，前端构建会执行 TypeScript 类型检查。

```powershell
conda activate tesla
Push-Location backend
python -m unittest discover -s tests
Pop-Location
npm.cmd run build --prefix frontend
```

## 文档

- [实时板块使用说明与常见问题](docs/realtime-sectors.md)
- [架构、接口与调试](docs/architecture.md)
- [软件安装清单](docs/software-inventory.md) · [依赖清单](docs/dependencies.md) · [数据源](docs/data-sources.md)
- [项目协作规则](AGENTS.md) · [对话与指令记录](docs/agent-ops/README.md)
