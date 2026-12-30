# 附件 C｜监控与回放接口（v0.3 待签）

[主契约](../仿真引擎接口契约.md) · [仿真引擎接口](engine-api.md) · [事件生命周期](event-lifecycle.md)

03C 对外提供浏览器接口，对内通过公开适配器访问 02A、02B；不直读私有表。发布内容不复制全量原始事件；引用以 `(run_id, seq)` 标识，引用档案须在保留期内可读。

## HTTP 候选接口

前缀 `/api/v1`，下表 `{r}` 表示运行 ID。每个请求校验身份、角色与场景运行归属。写操作使用幂等键并审计；异步请求接收返回 202 和跟踪键，界面先显示待执行，以最终状态更新。未登录 401、越权 403、版本或幂等冲突 409、非法输入 422。错误对象见附件 A。

| 路径 | 用途 |
| --- | --- |
| `POST /sessions`、`DELETE /sessions/current`、`GET /me`、`GET/POST /users`、`PATCH /users/{id}` | 认证、角色、账户管理。 |
| `GET /scenes`、`GET /scenes/{id}`、`POST /runs`、`GET /runs/{r}` | 查场景、创建运行、读运行及其锁定场景。 |
| `POST /runs/{r}/plans`、`POST /runs/{r}/plans/{id}/confirm` | 分解预览、按计划 revision 和规则版本确认；确认不是准入。 |
| `POST /runs/{r}/commands`、`GET /runs/{r}/commands/{id}` | 运行控制与结果对账。外部不得直接构造 `INSTALL_ROUTE`、`SWITCH_RULES`、`CONFIRM_PLAN`。 |
| `GET /runs/{r}/events`、`GET /runs/{r}/replay`、`GET /runs/{r}/alarms/{seq}/causes` | 分页查询、按时间或 seq 定位、告警因果链；标注截止水位和历史版本。 |
| `GET /runs/{r}/alarms`、`POST /runs/{r}/alarms/{seq}/ack` | 告警筛选和人工确认；聚合条目可展开原始序号，确认单独写审计。 |
| `GET /rules/{version}`、`POST /rules`、`GET /audit` | 历史规则查询、规则提交和审计；以实际生效事件更新运行规则。 |
| `POST /runs/{r}/reports`、`GET /reports/{id}`、`GET /reports/{id}/file?format=md` 或 `?format=docx` | 按固定事件和审计截止生成报告；预览、下载对应同一报告 ID。 |

## WebSocket 候选协议

在 `WS /api/v1/stream` 传 JSON，消息以 `op` 区分。每次订阅与重连校验权限。

| 方向 | 消息 | 约定 |
| --- | --- | --- |
| 浏览器 → 03C | `SUBSCRIBE {scene_id,run_id,last_seq}` | 以最后连续应用的序号续传；首次从 0 或业务快照截止开始。非法跨运行或超过可发布前缀的游标拒绝或明确要求重新同步。 |
| 03C → 浏览器 | `READY {run_id,through_seq}`、`EVENTS {run_id,from_seq,to_seq,items}` | 先固定会话可交付上界，补发后再追赶；批内含首尾，按原 seq 连续。 |
| 浏览器 → 03C | `ACK {run_id,last_seq}` | 仅更新该会话 `B`；遇缺口不得跳过，不作为 03C 持久化确认。 |
| 03C → 浏览器 | `DEGRADED {run_id,after_seq,through_seq,reason}`、`RECOVERED {run_id,last_seq}` | 慢端走补读；仅可舍弃可重取的派生副本，提示不得推进序号。 |
| 双向 | `PING/PONG`、`ERROR {code,reason}` | 保活和错误不计入规范序号。 |

## 业务快照、报告与取证

`ReplaySnapshot` 至少记录 `scene_id,run_id,through_seq,tick`、规则/计划版本、设备机器人、最新采样及采样步、任务、路径、告警及轨迹索引。目标 `q` 选择最近的 `s≤q` 并应用 `(s,q]`；按时间定位先调用 `locate`，按因果引用读取用 `get`。业务快照不替代 02A 仿真状态快照；快照频率由 03C 决定并可比较 200/500/1000 条和全量回放。回放游标与实时游标独立。

报告固定 `run_id,through_seq,audit_cutoff`，按原始 `point.reached`、`alarm.raised`、`safety.decision` 的 `BLOCK` 判定去重计数。审计按自身截止点合并，不改写历史。引用缺失明确展示证据缺口，不能把时间相近当因果。验收分别取五端原始连续序列、断线追平和十万事件定位时延，不以 02A 查询指标替代定位指标。
