# API 接入记录

本机 OpenAPI 报告 2.10.0。诊断页面只读取健康检查和 OpenAPI，自行检查目标 GET 是否存在和必要参数是否声明；存在不代表兼容或安全。账号列表和账号信息缺少 `source`，年度 meta/cards 也缺少 `source`，因此不能满足数据请求必须显式使用 decrypted 的条件，均未启用。

已观察到 messages 参数包括 account、username、limit、offset、order、scan_offset、scan_limit、source；尚未验证返回结构、游标推进或完整性。不得用总数或 offset 证明全量。所有数据接口均未调用，也未实现消息映射或分页。访问白名单之外的请求会被拒绝。

公开源码审计发现 accounts 可能安排实时同步、sessions 可能创建缓存表，其他重点接口的共同账号解析路径可能写 `_source.json`。这八个接口均列为 D 且禁用；其他未审计接口仍按 C 禁用。诊断页面显示的 C/D 是对已审计公开版本的保守状态，不能证明远端服务身份或行为。详细证据见 [DATA_SECURITY.md](DATA_SECURITY.md)。

`schema.py` 提供离线候选消息映射，只处理调用方提供的响应对象，不发网络请求。映射前要求响应中的 account、username、source 与显式请求范围一致，严格拒绝错误类型；缺失字段为空，媒体占位描述不会作为文本正文。文本内容也标记为上游渲染值，不宣称是数据库原文。映射依据公开源码和模拟响应，尚未与实际安全只读接口验证；缺失 ID 时不得据此进行完整性验收或生成报告。分页适配器、可靠游标、数据覆盖与恢复尚未实现。

Stage 1D 新增的 `research/snapshot_paging.py` 是仅供独立快照研究的单表游标验证器，不发现源文件、不调用 API，也没有接入正式流程。它不是全账号读取器；快照可信性、文件哈希验证和跨表、跨分片的去重由调用方负责。它尚未读取或映射消息正文，也不证明上游历史覆盖。

## 本地冻结副本报告入口

新增 `GET /api/local-data/real-report?year=2025&kind=all|person|group`。该路径只访问项目内既存 `.runtime/stage1d-private` 副本，不调用 WeChatDataAnalysis 或其他外部 API，不触发同步。账号由 `session.db` 哈希匿名标识。消息表先按该副本 `SessionTable.username` 的摘要关联；Stage 1E 还允许在同一消息分库内，以 `Name2Id.user_name` 且 `is_session=1` 唯一匹配表名摘要。该增量关系已在 62 张原未关联表上逐表核对。

适配器使用 SQLite `mode=ro&immutable=1`、`PRAGMA query_only=ON` 和现有 `SnapshotPager` 的 rowid 连续页能力，每页最多 500 行。读取后检查副本 SHA-256 是否稳定；不写消息正文缓存，只返回月/日/小时/星期/会话计数和明确的覆盖状态。Stage 1E 使用 Git 忽略的本机报告聚合缓存来避免重读未变化分库。多分库相同会话的记录保留，不按 `local_id` 或 `server_id` 自动去重。报告范围仅支持 2025；类型映射和发送方向明确为未验证，因此不展示对应推断。

真实报告当前只是冻结副本上的部分范围试运行，不能声称账号完整历史或完整年度覆盖。前端的 DEMO 与本地真实来源独立选择；切换真实数据只请求本地后端聚合接口。为避免重复解析已经核对的 835 张表，Stage 1E 的本机聚合缓存由既有聚合与新增 62 张已映射表合并，缓存只含报告统计、会话标签和覆盖标志，不含消息正文；缓存受代码校验且位于 Git 忽略的 `.runtime`。不得提交真实账号、消息或真实报告统计。
