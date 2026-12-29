# 附件 C · 03C 监控与事件回放

[返回主契约](README.md) · [数据定义](platform.schema.json) · [联调用例](../../integration/README.md)

## 浏览器接口

统一前缀 `/api/v1`，下表的 `/runs/{r}` 均须校验场景和运行归属。POST 写入使用幂等键并记录主体，消息内容有误 422，未登录 401，已登录越权 403，版本冲突 409。已接收的异步操作及 COMMAND_PENDING 查询返回 202 和追踪键，界面显示待执行，不能提前显示成功。

| 路径 | 用途 |
|---|---|
| `POST /sessions`、`DELETE /sessions/current`、`GET /me`、`GET/POST /users`、`PATCH /users/{id}` | 登录、注销、当前角色、管理员维护用户。 |
| `GET /scenes`、`GET /scenes/{id}`、`POST /runs`、`GET /runs/{r}` | 场景清单及详情、创建、读取运行元数据与初始场景。运行详情通过 get_run_manifest 取得归档生效副本，不能按同名场景取当前值。 |
| `POST /runs/{r}/plans`、`POST /runs/{r}/plans/{id}/confirm` | 请求 B 分解，返回只读版本。确认传 revision 和预览所用规则版本，服务端按已存副本生成 CONFIRM_PLAN。 |
| `POST /runs/{r}/commands`、`GET /runs/{r}/commands/{id}` | 控制与结果。外部不可伪造 INSTALL_ROUTE、SWITCH_RULES、CONFIRM_PLAN。专用入口产生内部命令。 |
| `GET /runs/{r}/events`、`GET /runs/{r}/replay`、`GET /runs/{r}/alarms/{seq}/causes` | 分页事件、时间或 seq 定位、完整前因图。返回所用水位和场景/规则版本。 |
| `GET /runs/{r}/alarms`、`POST /runs/{r}/alarms/{seq}/ack` | 筛选及确认。聚合条目展开到原始序号，批量操作明确列出每个对象。 |
| `GET /rules/{version}`、`POST /rules`、`GET /audit` | 读取历史规则、提交新版本和查询审计。B 负责校验编译，A 记录实际切换，失败维持旧版。 |
| `POST /runs/{r}/reports`、`GET /reports/{id}`、`GET /reports/{id}/file?format=md或docx` | 固定截止序号和审计截止点生成两种报告，预览与下载核对相同报告 ID。 |
| `WS /api/v1/stream` | 登录后订阅整次运行，消息种类见下文。 |

**WebSocket 消息**　每次连接与重新订阅都校验身份和场景权限。首版传输 JSON，按完整运行订阅。下表记作“消息名 + 字段”，实际传输在同一对象中用 op 表示消息名，如 `{"op":"SUBSCRIBE","scene_id":"S01","run_id":"demo-block","last_seq":5}`。

| 方向 | 消息 | 语义 |
|---|---|---|
| 浏览器→C | `SUBSCRIBE {scene_id,run_id,last_seq}` | 从零开始或携带已连续应用的序号。非法跨运行游标拒绝，超出 H 重新同步。 |
| C→浏览器 | `READY {run_id,through_seq}`，`EVENTS {run_id,from_seq,to_seq,items}` | 先补发 (last_seq,H]，再从 H+1 追赶。批内两端含端点，items 为连续原始事件。 |
| 浏览器→C | `ACK {run_id,last_seq}` | 只确认已连续应用的记录，遇到缺口停在缺口前。 |
| C→浏览器 | `DEGRADED {run_id,after_seq,through_seq,reason}`，`RECOVERED {run_id,last_seq}` | 缓冲满时丢弃可重取的快照副本，保留变更，改走按游标补发。紧急告警可另发提示，提示不推进 seq。 |
| 双向 | `PING/PONG`，`ERROR {code,reason}` | 传输保活、权限过期和错误均在流外处理。 |

C 为每个运行维护独立投影，规范事件沿用 A 序号。重连桥接用可重读存档，按键幂等处理重发。正常五端必须直接比较收到的原始序列，另测断线、慢端退化与追平。新开页面可获取截至 s 的快照并从 s+1 订阅，完整序列验收从 0 开始。

**回放。** C 的快照至少带 scene_id、run_id、v、through_seq、tick、场景和规则版本、控制模式与倍速、设备、机器人、传感器最后值和采样步、路径、任务队列、告警状态、轨迹分段索引及引用的计划版本。首版每 500 条完整事件生成一次派生快照，实验比较 200/500/1000。目标为 q 时选最近的 s≤q，应用 (s,q]。回放单步默认推进一个事件，另提供跳到下一 tick.end。时间轴按仿真时间，告警详情可精确到 seq。按类型筛选仅改变展示。前端虚拟列表和分段轨迹按需加载，连续拖动只采纳最新请求。保留独立实时游标，退出回放后切回最新真实状态。

**报告与追因。** 以 run_id、through_seq 和 audit_cutoff 固定范围。到点统计 point.reached，告警统计 alarm.raised，拦截统计 verdict=BLOCK 的 safety.decision。按原始事件键去重，不按界面聚合行或任务数统计。通过关联 ID 获取动作及传感器读数、到点、异常和规则依据。人工确认按审计截止点合并，历史事实不被改写。告警逆向遍历 cause_seqs，按键去重，引用缺失显式显示证据缺口。时间相近无直接引用的记录只列为同期事件。

## 持久化与权限

管理员管理用户、修改规则、注入及清除故障。值班员和管理员可确认计划、控制运行、处置告警、生成并下载报告。观察员只读监控、回放和报告预览。每次读写按场景授权，重新订阅也须验证，权限撤销立即停推。外部不得提交持久化确认或内部路径命令。请求体错误返回 422，缺少认证 401，越权 403，找不到资源 404，状态或版本冲突 409，档案已清理 410，暂不可用 503。HTTP 错误体使用附件 A 的 Error，WS 的 ERROR 仅传摘要。全部写操作和拒绝尝试记审计，敏感值脱敏。

启动、重连和定期巡检按[附件 D](event-lifecycle.md)枚举运行。每次事务按运行锁定业务游标，写入事件引用、投影和新游标后才提交确认。后台补读和当前订阅分开调度。GET /runs/{r}/replay 接受固定 through_seq 和目标 seq 或 sim_time_ms 之一，响应包含业务快照、目标序号和分页增量。ReplaySnapshot 内的 engine 来自同一前缀的仿真状态，tasks、paths、alarms 等只反映该前缀。前缀内无快照可用时从初始状态重建。audit_cutoff 为本系统单调审计记录号，重现历史处置时须绑定相同截止点。按事件位置与审计截止点双重定位。通过快照恢复不能推进后端确认或其他会话游标。

## 处置记录与报告截止点

03C 以每个运行独立的单调 audit_id 归档人工操作。写入告警处置后提交审计事务，再向该运行已授权会话发送 AUDIT_CHANGED {run_id,audit_cutoff}。该提示不改变 seq 或 B。连接、重连、定期轮询及收到提示时调用 GET /runs/{r}/audit-delta?after=...&through=...，限返回本角色可见的告警处置，包含 alarm_seq、audit_id、状态及允许展示的处理说明。省略 through 则首请求锁定当前上界，按 (after,through] 分页返回 items、next_cursor、through、has_more。跨页保持同一上界，页面按 audit_id 去重。该接口不授权访问管理员审计日志。

回放到 (q,a) 时必须使用同运行 s≤q、快照审计位置 b≤a 的快照。先补事件 (s,q]。快照中已有的告警只补 (b,a] 的可见处置。对增量中新出现的告警，按运行与告警序号补查截至 a 的全部可见处置，包含 b 之前已经登记的记录，按 audit_id 顺序应用；快照不得引用当时尚未出现的告警。若请求较早的审计点，改用更早快照或从头还原。实时查看已终止运行仍可刷新处置；固定截止点的历史报告保持不变。

普通报告默认取 C 和同一事务可见的审计上界，并标明处理进度。显式请求 q>C 时返回 202 待补齐；超过已公布 H 返回 422。最终报告必须等 T 已知且 C=T，档案缺失返回 503 或 410。报告导出和预览绑定同一组截止点。
