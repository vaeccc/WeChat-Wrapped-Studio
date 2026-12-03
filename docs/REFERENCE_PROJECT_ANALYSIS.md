# 参考项目源码分析

研究日期 2026-12-03。仅在仓库外临时检视，不复制或再分发其代码。结论适用于下列具体提交，不自动适用于其他版本。

## WeChatDataAnalysis

公开 v2.10.0，提交 `975d1231b76185533f9b2515df46eadc03feaa7e`。`routers/chat.py:list_chat_accounts`、`list_chat_sessions`、`list_chat_messages`、`get_chat_message_daily_counts`，以及 `routers/chat_contacts.py` 的联系人三条路由和 `_run_contacts_read_with_fallback` 实现本机 REST 读取。具体风险、SQL 和调用链见 [DATA_SECURITY.md](DATA_SECURITY.md)。不能借用其 GET 就是安全的假设，也不复制微信解密或数据库代码；本机二进制对应关系未证实。

## bluntvoice/wechat-chat-summary

提交 `d71d311e08e15a7a680f24bbcdcfb635b8561b36`。仓库根目录未发现独立 LICENSE，不假定允许复制；以下仅记录行为和独立设计启示。

| 源码与函数 | 实际实现与借鉴 | 不采用或待解决 |
| --- | --- | --- |
| `wechat_data_api.py:WeChatDataAPIClient.iter_messages` | 倒序请求，跟踪首页末页 ID 组合，按时间筛选，offset 加实际行数。可借鉴对不推进的检测。 | 上限可到 1000，依赖 offset/hasMore 和短页；不足以证明无遗漏，也未处理 progressive 双游标。不能直接用于本项目。 |
| `fetching.py:_fetch_structured_messages_once`、`resolve_sender_display` | 读取联系人资料、映射发送者和类型，按时间及 ID 排序。 | 它会按时间、发送者、类型、内容指纹去重并在无 ID 时合成 ID；可能丢失不同的同内容消息。本项目应保留原始 ID，缺失则显式不完整，不能猜测。 |
| `stats.py:build_local_stats`、`build_time_segment_breakdown` | 在本地由程序统计时间与计数，可借鉴分离确定性计算和 AI 叙事。 | 它面向群聊，统计口径和覆盖不能直接视为年度口径。 |
| `chunking.py:build_chunks` | 联合消息数、字符数、时间跨度、时间间隔与话题相似度切分。 | 字符数不是精确 token；年度边界与来源引用需独立定义。 |
| `pipeline.py:run_map_stage`、`run_reduce_stage`、`run_final_stage`；`llm.py:OpenAICompatibleClient` | 分片 Map、分组多轮 Reduce、Final；缓存阶段指纹。 | Reduce 和 Final 输入会落盘，需考虑隐私；不得引入自动外发、日报或把模型估算当统计事实。 |
| `report_schema.py:validate_report_schema_2_2`、`build_report_document` | 用 JSON Schema 验证版本化报告对象并分离 stats/content。 | 当前 schema 为群聊报告，应独立设计年度范围、数据完整性与引用。 |
| `history_store.py:HistoryStore` | SQLite 管理报告元数据、内容与导出路径。 | 本项目需要账号/会话隔离、最小保存和单独清除，不能复用历史库。 |
| `rendering.py:render_html_report`；`transport.py:export_report_image_with_playwright`、`plan_png_slices`、`validate_png_dimensions` | HTML 渲染、浏览器截图；长图分片并校验尺寸。 | 不采用发送到微信的函数；输出 HTML/PNG/PDF 须从同一结构化数据生成，检查超长截断。 |

根目录 `requirements.txt` 列出 Playwright、Pillow、jieba、jsonschema 等；未将其引入本项目。将来采用具体依赖前须逐项核验版本、直接/间接依赖及许可；仅研究功能不等于许可审查通过。

## frankielam/wechat-chat-summary

提交 `8a8f23d814726326f83cff3bbd0bfbda888b3285`，仓库附 MIT 许可；仍不复制代码。`main.go:processEmails` 从邮件提取/尝试 Base64 解码后将文本替换进配置 prompt；`CallChatGPT`、`Requester`、`ApiResponse` 和 `parseLLMResponse` 区分 OpenAI/Qwen 请求及响应。可借鉴把模型协议和响应解析分开，但其单段 prompt 替换、脆弱的字符串拆分不能充当可靠年度处理或 JSON 校验。`fetchEmails`、`sendSummaryEmail`、`sendSummaryToWeCom` 涉及 IMAP、SMTP、推送，均不采用。Go 依赖未引入；未来引入任何依赖须另行核验许可。
