# WeChat Wrapped Studio

Windows 本地网页工程，计划使用 WeChatDataAnalysis 已解密数据构建年度总结。当前为**安全诊断阶段**：数据接口尚未通过完整审计，账号、联系人及消息读取尚不可用，不生成报告。

## 安装与启动

需要 Windows 10/11、Python 3.11+、Node.js 20+。先启动 WeChatDataAnalysis，再于项目根目录执行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
cd frontend
npm ci
cd ..
scripts\start.bat
```

启动后会尝试在 Chrome 或 Edge 打开 http://127.0.0.1:15173；若未找到浏览器，请手动打开。在数据源管理中可临时修改目标地址并检查。运行 `scripts\diagnose.bat` 检查服务，`scripts\stop.bat` 停止由脚本启动且身份匹配的服务进程，不关闭浏览器。运行记录和日志位于独立的 `.runtime/`。端口被占用时启动会拒绝执行。地址只允许 `http://127.0.0.1:端口`，当前不持久化；可通过环境变量 `WECHAT_API_URL` 设置默认值。

## 验证

```powershell
cd backend
..\.venv\Scripts\python -m pytest -q
..\.venv\Scripts\ruff check .
cd ..\frontend
npm run build
npm run lint
npm run format:check
```

后端只允许 GET 上游健康和 OpenAPI；不允许重定向、代理、远程地址或其他路径。健康检查是诊断例外：上游该接口没有 `source` 参数且源码会写调试日志；OpenAPI 也没有 `source`。任何微信数据接口都未启用。参见[安全审计](docs/DATA_SECURITY.md)、[接口记录](docs/API_INTEGRATION.md)和[测试报告](docs/TEST_REPORT.md)。切勿将真实微信数据放入仓库或提交到 Git。

离线消息模型仅用于基于模拟响应的开发验证；它尚未接入真实数据、分页、统计或报告流程。
