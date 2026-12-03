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
| `/api/chat/account_info` | D | `resolve_chat_account_context` 可写 `_source.json`；没有 source 参数。 |
| `/api/chat/sessions` | D | `list_chat_sessions` 在缺少缓存时调用 `build_session_last_message_table` 自修复；`session_last_message.py` 包含建表和 commit。即使显式 decrypted 也不能把 GET 等同于只读。 |
| `/api/chat/contacts` | D | 账号解析可能写 `_source.json`；此外 decrypted 分支使用普通 `sqlite3.connect`。 |
| `/api/chat/contacts/profile` | D | 账号解析可能写 `_source.json`；之后 `_run_contacts_read_with_fallback` 调用联系人资料读取。 |
| `/api/chat/contacts/group_members` | D | 账号解析可能写 `_source.json`；decrypted 分支普通 SQLite 连接并 SELECT，返回 `hasMore`、`nextOffset`。 |
| `/api/chat/messages` | D | 账号解析可能写 `_source.json`；默认 source 为空时还存在 realtime→decrypted 自修复写入。显式 decrypted 可避开该自修复条件，但不能避开账号解析。 |
| `/api/chat/messages/daily_counts` | D | 账号解析可能写 `_source.json`；之后 decrypted 消息分库聚合使用 `mode=ro`，SQL 聚合用系统本地时间。 |

联系人 fallback 在已检查源码中由 realtime 失败回退 decrypted；不能据此推断所有其他路由的回退行为。messages 的源码还提供普通 offset 和 progressive 的 `nextScanOffset` / `nextFilterOffset`，`total` 在部分路径是 `offset + page + hasMore` 的估算；缺少真实版本的分页完整性证明。本次没有调用上述八个数据接口，也没有检查或修改微信数据库。日常上游进程可能自行写文件；未取得前后文件快照，因此不能声称上游目录未变化。

## Stage 1D：共享账号解析副作用

公开源码 `chat_helpers.py:_resolve_account_dir` 调用 `chat_accounts.py:resolve_chat_account_context`，后者在存在 source 信息时调用 `_maybe_write_source_info`；满足条件时创建账号目录或写入 `_source.json`。`account_info` 直接调用该解析函数，联系人、会话、消息、daily_counts 经 `_resolve_account_dir` 调用。故所有八条重点接口按项目禁止写入原项目文件的要求列为 D；这是源码中存在条件写入路径，并非声称每次请求都会写入。源码与二进制一致性仍未证明，均未实际调用。

Stage 1D 仅对经用户暂停上游后的 SQLite 文件进行文件级读取和副本研究，不通过 SQLite 打开源文件。副本上的只读验证、哈希范围和限制见 [READ_ONLY_VALIDATION_REPORT.md](READ_ONLY_VALIDATION_REPORT.md)。这些检查未覆盖上游整个目录的系统级文件访问，也不能证明所有账号和数据的绝对完整性。

追加的跨分库重复研究仅接受调用方提供的连接，不发现或打开源路径；临时比较索引使用内存 SQLite 且设置 `temp_store=MEMORY`，只返回汇总计数。调用方仍须证明连接属于同一账号的冻结副本；`server_id` 相同仅是候选而非可自动去重的依据。

合成 WAL 实验中，只读 SQLite Backup API 访问前后主数据库及 WAL 哈希未变，但 SHM 哈希发生变化。该结果不能推广为所有系统的行为；它证明本机至少存在不修改主库仍改变源目录辅助文件的路径，因此禁止仅凭 `mode=ro` 对真实源库执行该备份。

追加的会话覆盖研究只接收调用方提供的副本连接，使用上游命名约定的 MD5 匹配表名，仅返回计数，不返回会话或表标识。它不能自行验证副本归属、源数据完整性或全部分库均已提供，输出明确保留 `complete_history_proven=False`。

发送者引用研究只对调用方提供的连接查询，不返回账户、会话、发送者标识或正文。原始 session 文件仅通过操作系统字节读取计算哈希以匹配副本，未通过 SQLite 打开；只读文件访问可能改变访问时间。目录名匹配属于未经验证的候选，不能用来认定真实发送方向或多账号隔离已验收。

Stage 1C 缓存基础目前没有路由入口，也没有连接真实数据。显式调用时只创建本项目 `.runtime/cache/wrapped-cache.sqlite3`，拒绝已存在的目录链接、junction 和数据库链接；初始化前还检查连接实际指向该固定文件，拒绝对外部数据库建表。缓存被 Git 忽略。检测不是对抗并发替换或恶意本机进程的完整保证。缓存 JSON 可包含明文消息，尚未实现加密、清理交互或单独 ACL 验收，因此不应存入真实数据；也不得将测试通过解释为真实数据安全验收。账户、会话、快照分别作为 SQLite 主键范围，游标和消息同事务写入；游标与快照身份仍须由可信数据源独立验证。

内部 `remove_scope` 在同一个缓存事务中按完整三元范围删除消息及对应游标，不访问源文件；失败时回滚。它尚未暴露 API 或用户界面，也不保证 SQLite 删除后的存储介质安全擦除。

联系人/会话索引与消息缓存共用独立缓存库，但按账号和快照隔离。索引可存储昵称、备注、头像地址及会话标题，属于明文敏感数据；搜索仅在本地执行，头像地址不会被该模块请求。索引清理仅删除指定账号与快照的索引，不删除消息缓存；消息须另按账号、会话及快照清理。两个清理方法都未暴露用户界面，也不承诺安全擦除。正式使用前仍需独立隐私、权限与来源验证。

索引分页记录限定范围的错误代码而非异常文本；记录、计数和检查点同事务提交。来源结束仅记为 `exhausted_unverified`，不能作为完整或零消息的证明。索引仍是明文且没有接入真实数据，快照哈希及外部游标由调用方负责核实。

## 本地冻结 SQLite 副本试运行

真实报告入口只读取已经存在的 `.runtime/stage1d-private` 冻结副本，不读取原始微信数据库、不复制或覆盖副本，不连接外部服务。适配器逐库拒绝 WAL/SHM/journal sidecar，首次扫描先记录数据库文件 SHA-256，再用 `mode=ro&immutable=1` 和 `query_only` 读取，并在扫描后重算哈希。报告分页读取元数据字段，不读取消息正文；仅有界 payload 验证在进程内短暂解码，不保存或记录正文。报告结果只聚合时间、原始类型和会话计数；Stage 1E 缓存位于 Git 忽略目录，仅含报告需要的统计和会话标签。

副本不等于已经验证的全历史。Stage 1E 使用同分库 `Name2Id.is_session=1` 唯一用户名摘要关联了原先未关联的 62 张表；仍有 7 个 SessionTable 项没有消息表、8 个有消息会话不能归类，跨分库候选未去重。账号身份匿名化，发送方向和类型映射未验收。`.runtime` 被 Git 忽略；不得把本地报告或其消息统计复制进仓库。报告缓存通过 session.db SHA-256 以及所选目录内数据库文件名、大小和修改时间验证；为避免逐请求重读大型分库，不逐请求计算全部消息库 SHA-256，若文件内容在保持大小和修改时间不变的情况下被替换，缓存校验无法检测，应重建缓存。

消息覆盖元数据只记录已观察到的时间极值、无法使用的时间戳数量和受限错误代码，不存储异常正文。预升级记录没有覆盖元数据时标记 `preexisting_untracked`，缺失时间数量为未知；不得以时间极值证明时间区间没有缺口。缓存仍未接入真实数据。

正文格式研究只在调用方提供的冻结副本连接上运行，输出聚合字节类别；受限 Zstandard 解压设定压缩输入、解压输出与窗口上限，拒绝尾随数据、异常帧和无效 UTF-8，不修改或输出解压内容。`zstandard` 的 [解压 API 文档](https://python-zstandard.readthedocs.io/en/latest/decompressor.html)指出，解压输出可能远大于输入；实现额外检查帧声明长度，不能只依赖 `max_output_size`。该研究代码未连接正式适配器；本机进程内存或操作系统交换文件仍可能包含暂时处理的数据。

原始类型研究只在调用方提供的副本连接上对 `local_type` 聚合，不读取正文或返回记录标识；遇到未知值不猜测类型。候选标签未通过真实内容语义比对，不能作为正式消息类型或统计口径。

年度分析原型未暴露 API 路由。独立的 HTTPS 模型传输仅在注入 provider、授权对象与输入摘要/规范化 URL/模型绑定且编排上下文匹配时调用；测试只使用模拟传输。授权对象不是用户确认界面，标识也不验证密钥所属账户；未来连接外部模型前必须完成真实用户确认、展示实际目的地并核实配置。结构化账号、会话、消息 ID 使用临时别名，但文本和时间仍是敏感信息，模块不自动脱敏。输出引用通过范围检查不等于叙事真实或没有泄露；详见 [AI_ANALYSIS.md](AI_ANALYSIS.md)。
