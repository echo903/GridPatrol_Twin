# 02　服务接口、数据库与权限

[方案首页](README.md) · [页面](01-web.md) · [推送和回放](03-stream.md) · [验收](04-acceptance.md)

## 1　服务分层

FastAPI 路由负责身份、请求解析和响应。应用服务负责状态变化和事务。PostgreSQL 仓储管理 03C 数据，02A 与 02B 通过适配器访问。每个请求、消费批次和报告任务各自使用短生命周期数据库会话。禁止把数据库事务跨越浏览器等待、模型推理或文件导出过程。

| 适配器 | 必需能力 | 故障时的行为 |
|---|---|---|
| ArchiveReader | list_runs、get_run_manifest、get_run_status、get_rules、read_events、query_events、get、locate、snapshot | 只读 02A 公共接口。缺档时展示不可用范围，单个坏运行不阻塞其余运行。 |
| EngineControl | CREATE、SUBMIT、STATUS、COMMAND_STATUS、ACK_PERSISTED | 关联请求 id 与响应 op 所需的结构。独立读任务持续排空 stdout，日志走 stderr。响应实际按请求 id 查原 op，过期响应不应用。运行器离线时由 A 的存档服务处理状态查询和持久化确认。 |
| Planner | decompose、compile_rules、plan_route | 进程外或专用工作进程执行耗时调用，返回来源、版本和错误。guard 与 after_step 留在运行器。 |
| FixtureReader | 与只读适配器同形，用小型静态场景和已记录事件 | 仅开发或演示配置显式启用，真服务故障不可自动切换为“成功”的模拟结果。 |

## 2　资源接口与返回值

统一前缀 `/api/v1`，R 代表 `/runs/{r}`。下表规定 03C 自有 DTO 和交互顺序。路由依照[附件 C](../../contracts/v1/monitoring-api.md)。未在附件中固定的分页、筛选参数和展示字段属于 03C 实现建议，不写进原始事件。共享对象按 [Schema](../../contracts/v1/platform.schema.json) 中的定义校验，特别注意非空前缀、版本、单位以及 JS 安全整数上限。

| 请求 | 输入和处理 | 成功返回或界面动作 |
|---|---|---|
| POST /sessions、DELETE /sessions/current、GET /me | 账号与密码登录、注销、恢复会话 | 角色、授权场景、会话到期时间。未登录跳转登录页。 |
| GET /scenes、GET /scenes/{id}、POST /runs、GET R | 按授权场景选择。创建时带场景 ID 与候选规则版本，服务端生成全局唯一 run_id。 | 返回运行标识。详情提供 Status、RunManifest 及 03C 的处理位置。历史视图以 effective_scene 为准。 |
| POST R/plans、POST R/plans/{id}/confirm | 输入自然语言，预览后传 revision、rules_version。服务端核对原计划与归属。 | 预览含步骤、来源、降级原因和版本。确认返回追踪键；继续看裁决与任务状态。 |
| POST R/commands、GET R/commands/{id} | 浏览器提交合法 kind、args、expected_tick 及幂等键，路径决定运行。服务端填 scene_id、run_id、v、command_id。 | 202 表示待处理。命令查询返回 Receipt 及可空结果，尚无回执时为 202 COMMAND_PENDING。 |
| GET R/events | types、from_ms、to_ms、through_seq、cursor、limit。时间范围左闭右开，首请求锁定上界，按仿真时间与 seq 升序。 | items、next_cursor、through_seq、has_more。默认 200，最大 1000，翻页绑定用户范围和筛选条件。 |
| GET R/replay | through_seq、audit_cutoff，seq 与 sim_time_ms 二选一。后续页传绑定同一请求的游标。 | 首包给快照或初始场景引用、目标序号、事件页和后续游标。处置增量分开取，见第 03 篇。 |
| GET R/alarms、GET R/alarms/{seq}/causes | 等级、来源、对象、区间、状态、事件与审计截止点；追因从原始告警 seq 出发 | 聚合列表与明细可切换，追因返回节点、边、缺失引用及分页位置。 |
| POST R/alarms/{seq}/ack、GET R/audit-delta | 确认传处理说明，按 after、through 和 cursor 读取该运行可见处置 | 返回 alarm_seq、audit_id、处理状态。跨页保持同一审计上界。 |
| POST R/reports、GET /reports/{id}、GET /reports/{id}/file | 阶段或最终报告，可带明确截止点。下载格式为 md 或 docx。 | 返回报告 ID、排队或生成状态、可预览内容及文件信息。文件端点重新授权。 |
| GET/POST /users、PATCH /users/{id}、GET /audit | 用户维护、角色与授权场景、按操作和结果查询审计 | 返回脱敏资料。权限变更使受影响会话立即重新授权。 |
| GET /rules/{version}、POST /rules | 读取时绑定有权访问的 run_id 和该运行引用的版本。提交新规则由 02B 编译，指定应用运行。 | 显示编译、待切换、生效或失败。以 rules.changed 更新图层。B 写入不可覆盖的版本文件，A 经 B 加载后归档。 |
| WS /stream | 登录后发 SUBSCRIBE。每次换运行重新校验。 | READY、EVENTS、降级与恢复提示，浏览器 ACK 只更新自身进度。 |

**查询上下文。** 事件页、回放和追因返回使用的 through_seq、场景版本及对应位置的规则版本，事件页以截止点为准，回放以目标为准，追因另标节点生效版本。放在 03C 的外层响应中，公共 Page 不加字段。授权的管理员和值班员在 GET R 请求中用 plan_id、revision、through_seq 查看任务确认摘要。沿 plan.confirmed 的直接前因找 CONFIRM_PLAN 的 command.result，用 (run_id,command_id) 关联发件箱、请求与审计，核对计划版本后仅返回确认人显示名、真实确认时间、版本和确认事件号。无记录的样例注明“无确认人资料”，观察员不得读取该摘要，任何用户都不能据此跨场景查询。

**路由补充。** 历史运行分页需要一个面向浏览器的清单。本版在 GET /scenes/{id} 的 03C 展示响应中增加按游标分页的已授权运行摘要，后端调用 list_runs 并按场景过滤。趋势与分段轨迹优先复用 R/events 筛选，必要时用同一路由的 view 参数返回只读摘要。此时摘要类型与 Page 分开，绝不作为连续续传输入。

### 暂停命令示例

以下为独立说明样例，字段取值不属于已录制的两次运行。浏览器带 `Idempotency-Key: ui-pause-42` 调用 POST /api/v1/runs/demo-live/commands。03C 核验后形成内部请求。

```json
{
  "v": "1.0",
  "scene_id": "S01",
  "run_id": "demo-live",
  "command_id": "cmd-pause-42",
  "expected_tick": 40,
  "kind": "PAUSE",
  "args": {}
}
```

浏览器在第 40 步点暂停，命令可能在第 42 步被实际处理。界面先显示“暂停中”，收到 APPLIED 后等待 control.changed 的 PAUSED。若回复丢失，用原 command_id 查询。重复点击重用原请求键；用户恢复后再次暂停属于新请求。

## 3　写操作、任务编排与异常

1. 按身份和资源校验操作权限、场景、版本与参数。以用户、请求方法、规范路径、幂等键唯一约束写请求，保存规范化参数摘要及响应引用。相同键内容不同返回 409；重放已成功的请求前仍需检查当前授权。登录按单次请求审计，禁止保存密码或明文登录请求。
2. 运行命令在同一数据库事务创建请求记录、命令发件箱和审计，提交成功后返回 202。调度任务按运行取待发项，普通命令保持顺序，急停优先发往可用控制通道。重试沿用 command_id，按实际作用边界对账。不得因重试换键重复执行。服务端未能持久化时不能宣称已收件。
3. 未知执行结果标为“待核对”。收取 COMMAND_STATUS 或 command.result 后校验运行、命令、类型、输入序号与生效步。若先收到事件再收到回执，保留最终事实，补对账时不能倒退为待执行。超时先查再重试，已拒绝显示原因。控制模式与机器人状态要看实际状态事件。
4. 模型超时、模板降级及动作合法性由 02B 处理。03C 展示计划来源，确认只提交服务器保存的原版。A 的 ROUTE_NEEDED 通知仅提供 run_id 和 request_seq。收到提示或定期补查时读取 STATUS.pending_route，核对请求号、任务、步骤、版本、起点和目标，以 (run_id,request_seq) 去重。提示过期则丢弃，按当前待办读归档场景并调用 B。回传 task_id、revision、step、request_seq、based_on_tick、rules_version、path，空路径也交给 A 处理。版本过期不强行安装。内部派发用独立服务身份并关联发起者，浏览器不能伪造内部命令。
5. 告警确认时锁定原告警，在同一事务写处理记录、当前确认状态和审计。重复同键返回原结果，其他人同时确认则返回已有处置及冲突提示，保留首位确认人。备注追加、原记录不可覆盖。终止后仍允许在权限范围内处置历史告警。事务提交后向该运行仍获授权的会话发送 AUDIT_CHANGED，携带 run_id 和 audit_cutoff，遗漏由轮询补齐。
6. 规则提交、新建运行和报告任务沿用幂等登记。运行创建请求丢失回执时先查同一运行，登记未完成创建，不能分配新运行冒充重试。模型和报告使用受限队列，失败可按原追踪键查询。

| 操作状态 | 页面允许的动作 |
|---|---|
| READY | 允许启动、终止。 |
| RUNNING | 暂停、1×/2×/4×、急停、终止。 |
| PAUSED | 恢复、单步、倍速、急停、终止。STEP 后保持暂停。 |
| 机器人 ESTOP | 禁止继续运动。先由有权限者清故障，再申请解除急停，经复核后显式续巡。 |
| TERMINATED | 禁用仿真写命令，仍可按权限看历史、处置告警及取报告。 |

动作区分当前模式与急停锁存，锁存优先。启动、暂停、恢复、单步、变速、终止、故障设置与清除、复核解锁和续巡均先确认运行对象、参数及影响。每项操作独立显示请求已受理、实际执行或拒绝、对应状态事实三个阶段。单步核对 tick.end，复核解锁和续巡分别核对机器人与任务状态。仿真急停按钮独立醒目，按钮明确标出运行对象与“确认急停”，一次明确点击即确认并发送，紧接着显示服务端受理和执行结果，避免多层弹窗延迟。该交互需在原型评审时与导师确认。以上仅为仿真控制。

## 4　PostgreSQL 逻辑模型

PostgreSQL 负责权限、审计、消费事务、多条件检索和报告复用。原始事件由 02A 追加存档。表内的“投影”表示从事件计算、能够按原始记录重建的业务结果。以下为建议迁移清单，省略通用创建、更新字段。

- 运行表 runs 的 run_id 为全局唯一文本主键，scene_id 必填。下表以 r 代表 run_id、q 代表 seq、a 代表 audit_id，均为实际列名的缩写。运行子表引用 runs，涉及多个实体时用包含 r 的复合外键。读写入口先校验场景授权再按运行查询。不能仅凭 T01、D01 或报告 ID 访问。
- 序号、毫秒和游标使用 BIGINT，跨端数值在 [0, 2⁵³−1] 内，实际事件序号从 1 开始。真实操作时间用带时区时间戳，按显示时区转换。结构化状态用 JSONB，常用筛选项拆列。业务主键优先用 UUID 或唯一文本。

| 表 | 主键或唯一约束 | 关键列与用途 |
|---|---|---|
| users、sessions、scene_grants | user_id、session_id、(user_id,scene_id) | 用户名唯一、口令摘要、角色、是否启用、授权版本；会话归属、失效时间与撤销标志。 |
| runs | r | scene_id、scene_version、contract_revision、首次发现时间、archive、最近状态、T。有效副本从 02A manifest 读取。 |
| stream_offsets | r | committed_seq 即 C、last_ack_seq、已应用 tick、当前规则、投影版本、异常原因。 |
| event_refs | (r,q) | sim_time_ms、tick、type、entity_id、source、内容摘要。保留轻量引用用于去重与证据定位，不复制每条 payload。 |
| live_state、snapshots | r；(r,through_seq,audit_cutoff,projection_version) | 当前紧凑状态及历史 ReplaySnapshot、快照格式、生成时间、有效标志。 |
| plans、tasks | (r,plan_id,revision)；(r,task_id) | 预览、来源、步骤、规则版、确认序号；当前步骤、状态及最后事件号。历史状态从快照与事件恢复。 |
| visits、actions、blocks | 各为 (r,q) | 到点的任务和点位、作业种类与读数、规则拦截实值与限值。保留步骤和计划版本引用，支持报告逐条核验。 |
| alarms、alarm_actions | (r,alarm_seq)；(r,a) | 等级、来源、告警码、对象、内容、关联集合、直接前因、仿真时间及当前确认标记；处理人、说明与时间。 |
| audit_head、audit_log | r；(r,a) | 运行内锁行分配下一序号。操作者、当时角色、时间、动作、目标、请求 ID、结果、命令或事件引用、脱敏差异。 |
| admin_audit | id | 登录与注销、用户管理、无运行归属或授权前被拒的操作。绑定请求与结果，屏蔽秘密。 |
| requests、outbox | (actor,method,path,key)；(r,command_id) | 参数摘要、响应引用；命令体、派发状态、尝试次数、回执、结果序号。服务身份也记录。 |
| reports | report_id | r、q、a、模板版本、状态、摘要、文件引用和错误。唯一 (r,q,a,模板版本,报告类型)。 |

**后台任务。** job_queue 以 job_id 为主键，保存 kind、r、目标位置、唯一业务键、状态、租约到期时间、尝试次数和错误摘要。消费跨越快照边界时与 C 同事务登记快照任务。最终报告按 (r,自动最终报告) 唯一登记，手动报告按报告唯一键登记。任务领取采用短事务，过期租约允许重新领取，完成时按领取标记比对，重复执行也只能发布一个结果。启动时扫描待处理和租约超时任务。

**索引与写入。** events 的实际引用表 event_refs 建 (r,sim_time_ms,q) 及 (r,type,sim_time_ms,q)。告警按 (r,level,sim_time_ms,alarm_seq) 和 (r,source,sim_time_ms,alarm_seq) 检索。alarm_actions 建 (r,alarm_seq,a)，snapshots 用 (r,projection_version,through_seq DESC,audit_cutoff DESC)，outbox 对待派发状态建局部索引。新查询记录执行计划与耗时，按实测取舍索引。稳定分页使用最后排序键及固定截止点，禁止跨筛选重用游标。

**并发边界。** 原始键只接受同内容重放。消费端按运行串行，以数据库锁和上一游标条件阻止并发覆盖。审计号按运行锁 audit_head 分配并随写操作提交，保证已读截止位置前不会晚出现记录。多表写统一加锁顺序为运行、消费位置、目标业务对象、审计头。记录未授权尝试用独立审计事务，避免随业务回滚丢失。底层快照写失败不发布该快照，保留上一个可用前缀。

## 5　角色、审计与错误呈现

下表均限于已授权场景。后端逐对象校验，前端按钮按相同能力隐藏或禁用。管理员也不能越过规则裁决。

| 能力 | 管理员 | 值班员 | 观察员 |
|---|---|---|---|
| 本人会话、监控、订阅、查询告警、历史回放、规则只读、报告预览 | 允许 | 允许 | 允许 |
| 新建运行、启动、暂停、恢复、变速、单步、终止 | 允许 | 允许 | 拒绝 |
| 任务分解和确认、急停、复核解锁、续巡 | 允许 | 允许 | 拒绝 |
| 告警确认及备注、生成和下载报告 | 允许 | 允许 | 拒绝 |
| 故障注入与清除、规则变更、用户授权、完整审计 | 允许 | 拒绝 | 拒绝 |
| 通用命令入口直接提交 INSTALL_ROUTE、SWITCH_RULES、CONFIRM_PLAN，伪造持久确认或修改原始历史 | 拒绝 | 拒绝 | 拒绝 |

同源服务端会话，登录成功后轮换会话标识。口令通过成熟库生成带盐摘要；Cookie 设置 HttpOnly、SameSite，正式 HTTPS 环境开启 Secure。写请求校验来源和防跨站请求令牌。WS 握手及每次订阅核验会话、Origin 和运行范围。用户禁用、注销或场景授权改变时提交后立即失效关联会话，取消发送任务、清缓冲并关闭连接；每次取页、推送和文件下载都复核权限。日志不保存口令、令牌或模型密钥。用户输入以文本展示，Markdown 预览禁用原始 HTML，下载使用受控文件引用。

所有应用写入口都记录发起、拒绝或完成。异步操作用相同请求 ID 关联发起和最终结果，含故障注入、计划确认、告警处理、规则修改及系统生成报告。内部投影批次另存运行、起止序号、结果与耗时等运维记录。发生审计写入失败，业务写入不提交，标记服务异常并告警。

按候选契约，未登录 401、越权 403、资源不存在 404、版本或状态冲突 409、已清理 410、参数错误 422、归档暂不可用 503。对外 Error 带 code、reason、retryable，字段错误附 path；已知命令带 command_id。403 不触发自动重试，409 刷新原始版本，503 保留最后可信状态并显示重连。档案错误不得显示为“零告警”。
