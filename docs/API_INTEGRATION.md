# API 接入记录

本机 OpenAPI 报告 2.10.0。诊断页面只读取健康检查和 OpenAPI，自行检查目标 GET 是否存在和必要参数是否声明；存在不代表兼容或安全。账号列表和账号信息缺少 `source`，年度 meta/cards 也缺少 `source`，因此不能满足数据请求必须显式使用 decrypted 的条件，均未启用。

已观察到 messages 参数包括 account、username、limit、offset、order、scan_offset、scan_limit、source；尚未验证返回结构、游标推进或完整性。不得用总数或 offset 证明全量。所有数据接口均未调用，也未实现消息映射或分页。访问白名单之外的请求会被拒绝。

公开源码审计发现 accounts 可能安排实时同步、sessions 可能创建缓存表；两者列为 D。其余重点接口调用链和已安装构建未闭合，保守列为 C，全部禁用。诊断页面显示的 C/D 是对已审计公开版本的保守状态，不能证明远端服务身份或行为。详细证据见 [DATA_SECURITY.md](DATA_SECURITY.md)。
