# 安全审计

本项目不连接上游数据库，不调用任何微信数据或写入接口。当前上游白名单只含 `/api/health` 和 `/openapi.json`；这两个诊断接口无 source 参数。其他接口一律禁用，HTTP 重定向和环境代理也禁用。后端和前端仅绑定 127.0.0.1；后端检查 Host 和客户端地址以降低 DNS 重绑定风险。

上游公开版本 2.10.0 对应提交 975d123 的 health 路由包含 debug 日志；因此不能宣称诊断请求对上游目录绝无写入。OpenAPI 暴露年度 meta/cards 没有 source 参数且存在 refresh 参数，不能证明只读。联系人路由存在来源回退辅助函数，必须完整追踪及核对发行构建后才能启用。公开源码与运行的二进制一致性尚未验证。当前没有执行全目录或数据库前后哈希检查，不能证明运行上游软件本身未写文件。

`.gitignore` 是辅助保护，不是隐私检测器；提交前仍应检查暂存内容。项目不会记录上游响应、账号标识或聊天内容。

## 2026-12-03 上游 2.10.0 审计

审计对象是公开标签 v2.10.0 的提交 `975d1231b76185533f9b2515df46eadc03feaa7e`，与本机进程的 OpenAPI 版本 2.10.0 和可执行文件版本 2.10.0.0 一致，但这只是版本标识，**不能证明构建一致**。本机可执行文件签名检查返回证书链根不受信任；未验证发行包哈希、构建依赖、编译配置或打包后的私有原生模块，因此差异和依赖版本均未核实。公开 `pyproject.toml` 声明 FastAPI 和 Uvicorn 的最低版本，不代表已安装构建使用的实际版本。

分级：A=源码与构建均确认只读；B=源码只读但构建一致性未验证；C=存在潜在副作用或审计未闭合；D=已发现不接受的路径。仅 A 可启用；目前没有 A。以下是对公开源码的保守分级，不是对本机二进制完整行为的证明。

| GET 接口 | 类别 | 已发现的调用链或未闭合点 |
| --- | --- | --- |
| `/api/chat/accounts` | D | `routers/chat.py:list_chat_accounts` 对满足条件的 direct 账号调用 `SNS_REALTIME_AUTOSYNC.ensure_account(..., schedule_startup=True)`；`sns_realtime_autosync.py:ensure_account` 可安排启动同步。没有 source 参数，禁止调用。 |
| `/api/chat/account_info` | C | `get_chat_account_info` 调用 `resolve_chat_account_context` 和 `_chat_account_context_public`，涉及实时状态和账号上下文；没有 source 参数，辅助路径与二进制尚未闭合。 |
| `/api/chat/sessions` | D | `list_chat_sessions` 在缺少缓存时调用 `build_session_last_message_table` 自修复；`session_last_message.py` 包含建表和 commit。即使显式 decrypted 也不能把 GET 等同于只读。 |
| `/api/chat/contacts` | C | `_run_contacts_read_with_fallback` → `_collect_contacts_for_account` → 多个 contact/session 查询；decrypted 分支使用普通 `sqlite3.connect`，并非强制只读 URI。存在头像 URL，不能自动请求头像。 |
| `/api/chat/contacts/profile` | C | `_run_contacts_read_with_fallback` → `_get_contact_profile_decrypted`；连接、日志及所有辅助路径尚未完成闭合审计。 |
| `/api/chat/contacts/group_members` | C | `_run_contacts_read_with_fallback` → `read_members`；decrypted 分支用普通 SQLite 连接并 SELECT，返回 `hasMore`、`nextOffset`。普通连接及 SQLite 附属文件副作用尚未排除。 |
| `/api/chat/messages` | C | `_collect_chat_messages` 等读取和消息后处理路径复杂；源码还存在默认 source 为空时的 realtime→decrypted 自修复写入。显式 decrypted 不满足该自修复分支条件，但不足以证明完整调用链无副作用。 |
| `/api/chat/messages/daily_counts` | C | `get_chat_message_daily_counts` → `_connect_realtime_for_chat_source` → `_iter_message_db_paths`；decrypted 查询明确使用 `mode=ro`，SQL 聚合用系统本地时间。日志、文件发现、SQLite WAL 和二进制尚未完全核实，不能升级为 B/A。 |

联系人 fallback 在已检查源码中由 realtime 失败回退 decrypted；不能据此推断所有其他路由的回退行为。messages 的源码还提供普通 offset 和 progressive 的 `nextScanOffset` / `nextFilterOffset`，`total` 在部分路径是 `offset + page + hasMore` 的估算；缺少真实版本的分页完整性证明。本次没有调用上述八个数据接口，也没有检查或修改微信数据库。日常上游进程可能自行写文件；未取得前后文件快照，因此不能声称上游目录未变化。
