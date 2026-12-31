# 股票辅助系统（tesla_sys）

在 Windows 上查看通达信的五个指数、自选股和自定义板块。工作台默认使用深色外观，可以并排比较多个板块，也可以展开单个板块查看个股分时。

## 日常使用

1. 按[首次配置](docs/realtime-sectors.md#第一次连接)设置通达信安装目录。在本机打开通达信并登录，即可通过客户端读取行情。已配置独立数据服务授权时，项目优先使用独立服务。
2. 双击项目根目录的 [启动主程序.bat](启动主程序.bat)。脚本会构建前端、启动本机服务并打开浏览器。关闭启动窗口即可停止服务。
3. 进入 [实时板块](http://127.0.0.1:8000/#sectors)，左侧首行固定显示**自选股**。点板块名切换内容，点右侧列标题展开分时简图。在通达信里添加股票。

**行情总览和实时板块每 30 秒自动刷新，随时可以手动刷新。** 在总览页点右上角的刷新按钮，更新指数和个股。在实时板块页点“自定义板块”旁的刷新按钮，重读板块名单并更新行情。切到其他浏览器标签页时暂停自动刷新。

**桌面客户端每轮都可能出现“刷新数据”进度条。** 未配置独立数据服务时，项目复用本机通达信的 TQ 连接。沪深北竞价和盘中有页面请求时，客户端行情缓存最多每 30 秒自动更新一次。指数和多个个股批次共用这次更新。本机一次实测耗时约 4.15 秒。手动刷新可以提前更新缓存，若距上次更新完成不足 5 秒，只重新读取快照。板块名单始终从本机文件读取。

**若显示“本机缓存”或“非实时”，请看样本时间。** 客户端连接出错后，项目暂停自动重连 30 秒，暂时使用[本机行情缓存](docs/realtime-sectors.md#本机行情缓存)。文件只覆盖部分沪深北标的，行情可能滞后数分钟或更久，缺失项留空。可手动刷新，提前尝试重连。

从通达信板块中移除股票时，先打开客户端并登录。在多板同屏或单板展开中，右键股票行，选择[从本板块删除](docs/realtime-sectors.md#从本板块删除股票)，核对板块和股票后点**确认删除**，会同步修改通达信中该板块的名单。同一股票在其他板块中的记录保留。

| 页面 | 可以做什么 | 数据来源 |
| --- | --- | --- |
| [行情总览](http://127.0.0.1:8000/#overview) | 查看全A等权、上证指数、深证成指、创业板指、科创50，回放已有分时，查看个股与涨跌排行 | 指数按可用数据展示。市场情绪和排行只统计自选股及全部自定义板块中有有效报价的沪深北 A 股，按代码去重，不代表全市场 |
| [实时板块](http://127.0.0.1:8000/#sectors) | 查看板块均值和分时简图，有相应数据时显示涨跌停和涨速。右键[给股票打标签](docs/realtime-sectors.md#给股票打标签)或从当前板块删除单只股票 | 名单取自本机通达信文件，标签只保存在本机 |

沪深北交易日从 **09:15** 开始刷新集合竞价行情。竞价图只记录页面实际收到的涨跌幅，09:30 起显示当日分时。桌面行情每轮随沪深北板块报价一起返回已有走势。**展开单板立即显示已有简图**，切换视图无需额外请求通达信。曲线按已有数据范围展开，缺口保持断开。

当天分钟线不全时，项目用同日本机记录和已结束分钟内实际收到的最后一笔快照补图。样本保存在项目数据目录的 `tdx_chart_samples.jsonl`，当天重启后可恢复。样本不代表正式分钟收盘价。详见[行情与时间](docs/realtime-sectors.md#行情与时间)。

**数据维护和通达信关联页**仍有独立的客户端操作。数据维护首次进入只查本地库，点“刷新状态”才检测通达信，手动采集可能触发客户端刷新。大红球页仅在可见且首次载入、切换股票或手动点“刷新分时”时读取对应分时。

## 首次部署

准备好 Conda、Node.js 和 npm。在新检出的项目根目录打开 PowerShell，按 [environment.yml](environment.yml) 创建 Python 3.11 环境，按 [前端锁文件](frontend/package-lock.json) 安装依赖。

```powershell
conda env create --file environment.yml
npm.cmd ci --prefix frontend
```

已有 `tesla` 环境时，跳过环境创建，可用 `conda run -n tesla python -m pip install -r backend/requirements.txt` 补齐 Python 依赖。启动脚本在 `E:\anaconda3`、`%USERPROFILE%\miniconda3` 和 `%USERPROFILE%\anaconda3` 下查找 `envs\tesla\python.exe`。日常查看板块无需初始化数据库。

## 还原历史行情

[2026-12-31 快照](data/snapshot-20261231/manifest.json)包含 5,582 个标的的已有行情、交易日历、目录库和采集状态。日线截至 2026-12-14，分钟线和分笔覆盖 2026-12-08 至 2026-12-11，部分交易日数据不全。压缩包按证券代码分组，共 67 份。个人复盘、板块名单、标签和本机配置均不在快照中。

在仓库根目录使用 Python 3.11 的 `tesla` 环境。只校验时执行第一条 Python 命令，需要还原时直接执行第二条，目标目录必须为空或尚未创建。

```powershell
conda activate tesla
Push-Location backend
python -m app.tasks.restore_snapshot
python -m app.tasks.restore_snapshot E:/tesla_restored
Pop-Location
```

还原时会先核对 SHA-256，再解压按证券存储的行情并更新目录库视图。需要同时生成按日副本时，在还原命令末尾加 `--by-date`，会额外写入约 2,100 万个文件。确认还原成功后，可将 `TESLA_DATA_DIR` 指向新目录。实时行情继续从通达信读取。

## 验证与开发

本地服务运行后可打开[健康检查](http://127.0.0.1:8000/api/v1/health)和[接口文档](http://127.0.0.1:8000/docs)。健康检查中的 `provider` 只对应保留的旧接口 `/api/v1/stocks`。行情总览使用[指数接口](http://127.0.0.1:8000/api/v1/indices)和[个股样本接口](http://127.0.0.1:8000/api/v1/indices/stocks)，与实时板块共用行情来源。板块名单同步状态和行情时间分别显示。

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
