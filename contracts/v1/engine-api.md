# 仿真引擎接口详案（讨论稿）

[候选契约与待确认项](README.md) · [交换结构](platform.schema.json) · [联调用例](../../integration/README.md)

本文保留初始设计的接口名称与技术选型供评审。签署前允许通过评审调整。公共样例只覆盖其中一部分。

## 1　共同数据字典

| 字段 | 约定 |
|---|---|
| v、scene_id、run_id | v 为字符串 1.0。一次运行锁定一个完整场景副本及 seed，创建新运行时由外层分配 run_id。任何跨运行对象引用都要校验范围。 |
| tick、sim_time_ms | 初始 tick=0。推进 n 步后仿真时间为 n×200 ms，整数存储。暂停和命令处理可以在同一 tick 产生事件。墙钟只用于调度、审计、超时和性能取证。 |
| seq、input_seq、command_id | seq 是 A 为每个运行分配的连续事件号，从 1 起。input_seq 是接受输入时按运行分配的顺序号。command_id 是调用方生成的幂等键。三个字段各有用途。整型不超过 JS 最大安全整数。 |
| type、source、entity_id、payload | type 与 payload 成对校验，source 标识事实生产方 02A 或 02B，A 统一写入。entity_id 指向对象、任务或场景。人工操作由 C 另表记账。 |
| cause_seqs | 同运行内更早事件的去重数组。无上游事实的根事件可为空。告警必须有直接依据，跨步可追到输入、传感器、故障或规则版本。B 同批因果用本地引用，A 解析为 seq 后再写。 |
| 世界坐标 | 场地左下为原点，x 向右、y 向上，单位 m，角度 rad，从 +x 逆时针，规范化至 [−π,π)。设备 v1 用轴对齐矩形中心和宽高，禁区用不重复首点的简单多边形。机器人按参考点计距。Canvas 统一翻转 y，拾取走逆变换。 |
| 时间、数值和状态 | 温度 °C、温升 K、湿度 %RH、电量 0–100、负载率 0–1、速度 m/s。truth 为真实位姿，estimate 为里程计估计。在线状态与机器人状态分开。无新采样时保留上次采样步，不用 0 代表缺失。比较边界使用内部精度，显示自行舍入。 |
| 场景与规则版本 | 保存原始场景、初值覆盖后的有效场景、算法/依赖版本、每版规则全文、规则生效序号、计划及版本。场景编号相同也须按运行加载副本。C 回放不读取当前编辑中的场景。 |

## 2　模块接口

以下为语言无关的逻辑签名。调用方传入已校验的值对象，返回不可变副本。每个查询可返回带 code、path、reason、retryable 的错误。命令还须关联 command_id。字段路径用 JSON Pointer。

### A 对外接口与适配器

| 接口 | 必须成立的行为 |
|---|---|
| `validate(scene) → Issue[]`，`create(scene, run_id, rules_version) → Run` | seed 来自 scene。失败不创建半成品运行。成功持久化元数据并生成 run.created。 |
| `start()`、`pause()`、`resume()`、`set_speed(factor)`、`step()`、`terminate()`、`inject_fault(target,fault,enabled)` | 均映射到统一命令入口，返回 Receipt。纯模块可直接用内存适配器测试。生产环境经授权通道调用。 |
| `submit(Command) → Receipt` | Receipt = run_id、command_id、input_seq、effective_tick、status。ACCEPTED 表示输入已存档，应用结果看 command.result。拒绝返回原因。相同运行内相同键和内容返回原结果，键同内容异报冲突。 |
| `observe() → Observation` | 只读观测含当前步、下一步、scene_id、rules_version、Robot、按 ID 排序的设备真值、最新传感器值及采样步、通信缺失步数、活动故障、确认计划/进度、剩余路径和相关事实引用。禁止用 1 Hz 位姿消息代替逐步观测。 |
| `advance(approved_action) → StateDelta + Draft[]` | A 计算一次 200 ms 物理步及到期观测。只接收经过裁决的动作，仍执行物理限幅、故障和急停锁存。纯模块无网络、数据库或 Web 依赖。 |
| `subscribe(after_seq) → EventIterator` | A 通过适配器暴露有序订阅。C 跨进程使用同语义的只读库按水位拉取，不在仿真线程等待网络发送。 |
| `watermark(run) → H`、`read(run, after_seq, through_seq, limit) → Page` | 读取 (after_seq, through_seq]，through_seq ≤ H。Page 含 items、next_cursor、through_seq、has_more。默认每页 200，最大 1000。 |
| `query(run, types, from_ms, to_ms, cursor, limit, through_seq) → Page`、`export(query) → JSONL 流` | 区间 [from_ms,to_ms)，按 (sim_time_ms,seq) 稳定升序，游标绑定筛选条件和截止水位。大结果流式导出。支持不传类型和场景内多次运行的隔离。 |
| `locate(run, sim_time_ms, through_seq) → seq`、`get(run,seq) → Event` | 时间定位返回不晚于目标的最后一条，空前缀为 0。越界拒绝或 UI 限制到合法范围。按序号精确查看同一仿真时刻的中间事实。 |

**进程协议**　标准输入输出均为 UTF-8 单行 JSON，单行建议上限 1 MiB，诊断只进 stderr。请求为 `{id,op,body}`，响应为 `{id,ok,body}` 或 `{id,ok:false,error}`，id 是请求关联 ID。op 为 CREATE、SUBMIT、STATUS，body 分别为有效场景与 run_id、rules_version，完整 Command，或 run_id 和可选 command_id。STATUS 返回模式、tick、H、可选回执与最终结果。异步通知 `{op:"PROGRESS",run_id,tick,through_seq}` 可合并。C 持续读管道，独立查询水位兜底，不能靠丢弃控制消息解除阻塞。进程私有通道只允许已授权的 API 和受信任的内部适配器调用。

### B 对外接口

| 接口 | 行为 |
|---|---|
| `decompose(text, scene_summary, provider) → PlanPreview` | 返回 plan、可读步骤、来源、重试次数和降级原因。摘要只含设备、任务点、充电桩与动作目录。模拟提供者沿用统一接口，另存 provider=MOCK，不新增第三种 plan.source。 |
| `compile_rules(document) → RuleBundle 或 Issue[]` | B 独立维护规则文件及其 Schema。通过结构及语义检查后输出不可变版本。C 只使用 B 返回的有效版本、距离、缓冲带与规则说明。 |
| `precheck(plan, observation, rules) → Decision[]` | 确认后、下发前检查完整计划。任一步 BLOCK 则整份计划不下发，记录命中的 step、规则依据和拒绝原因。通过也记录。 |
| `plan_route(scene, start, target, rules, revision) → RouteResult` | 步外计算。返回 path、task_id、基准步、场景/规则/计划版本、起点、失败原因。运行适配器确认有效性后才生成 INSTALL_ROUTE，期间安全等待。 |
| `guard(observation, candidate, rules, horizon=25) → GuardResult` | 同步纯函数。输出 decisions、动作、任务进度、告警草稿和关联引用。动作含 step、target、目标速度、朝向、作业种类与剩余步数。候选动作需匹配已确认任务。无有效结果不得沿用上一步运动。 |
| `checkpoint(task_id) → ResumePoint` | 保存确认计划版本、首个未完成步骤、已到点/已计费标志、已完成动作、剩余作业步和路径版本。解除异常后重新校验、重新规划，再恢复。 |
| `after_step(observation, applied, drafts, rules) → Draft[]` | B 读取刚完成的物理步、实际执行结果和新采样，生成任务进度、过热等后置判断及告警。不能在此补批本步已经执行的运动。 |

**A 与 B 的逐步交接。** Observation 的字段为 scene_id、run_id、tick、next_tick、rules_version、robot、devices、samples、missing_heartbeats、faults、mission、refs。robot 用 Schema 的 robot，devices 按设备 ID 映射到 device.state 负载，samples 按对象 ID 和传感器名取最新 sensor.sample 负载，faults 为启用中的 target、fault 对列表。mission 空闲时为 null，执行时包含 plan、step、status、remaining_ticks、path、path_index。refs 保存引用过的事件号。静态几何由创建时的不可变场景提供。

候选动作由 B 的 `propose(observation, rules) → Candidate` 生成，字段为 task_id、step、action、target、speed_mps、heading_rad、hv_mode、remaining_ticks、segment、forecast。segment 是始末两个坐标，forecast 是随后 25 步的预测终点序列，提前停止则用停点填满。无任务时返回 null，A 仍更新采样、故障和环境，B 仍做适用判断。GuardResult 返回 approved、drafts 和 checkpoint，approved 为允许或修正后的候选动作，null 表示本步零位移且不推进作业。A 校验适用限速与几何一致性，不能自行放宽 B 的限制。

Draft 固定为 local_id、source、type、entity_id、payload、parents。parents 每项为 `{"seq":整数}` 或 `{"local_id":"同批更早草稿标识"}`。按显式依赖先后写入，环或找不到父项则整批拒绝并暂停。来源固定由 B 给出 route.changed、task.changed、safety.decision，alarm.raised 按报警归属划分，其他规范事件由 A 出具。A 对真实发生的每次状态变化写入足以还原状态的完整负载。接收时按 Schema、引用关系和版本分层校验。

### 跨进程交接细则

1. **确认与准入分开。** CONFIRM_PLAN 的 APPLIED 只表示指定计划版本已由人确认。C 收到 plan.confirmed 显示“已确认，等待校验”，收到 task.changed 的 BLOCKED 才显示“已拦截”，以 ACTIVE 作为执行依据。相同任务不同版本按 plan_id、revision 识别。执行期间不得静默替换版本。规则版本 R1 和机器人编号 R1 属于不同字段，不可互作外键。
2. **请求路径。** 任务通过预检后，B 给出 QUEUED 或 PAUSED 的 task.changed 作为规划依据。A 提交后经管道通知 C，消息为 `{op:"ROUTE_NEEDED",run_id,request_seq}`。request_seq 指向该事件。C 可用 STATUS 的 pending_route 字段补取未完成请求，字段含 request_seq、task_id、step、revision、based_on_tick、rules_version、起点 start 和目标 target。无请求时为 null。C 读取该运行场景，调用 B 的步外入口，原样带回请求标识。每次重规划都生成新依据，重复通知只计算一次。
3. **安装路径。** INSTALL_ROUTE 的 args 必须含 task_id、revision、step、request_seq、based_on_tick、rules_version、path。与当前待处理请求逐项比对，路径首点等于冻结起点，末点为任务目标，坐标误差容许 0.000001 m。允许等待期间仿真步增加，但位置、计划、步骤、故障和规则必须仍有效。失效则拒绝，清除旧请求并按需重规划。无路时同一请求以空路径上报失败，任务暂停并产生带原因的裁决，绝不进入运动。示例片段省略步外握手。
4. **规则分发。** C 授权后调用 B 编译，B 将验证通过的只读规则文件按唯一版本写至本地共享卷，禁止覆盖。A 通过 B 的加载入口按版本读取并在运行中归档。只有 rules.changed 生效后 C 才更新正在运行的图层。C 的管理界面显示待生效、已生效、失败三种结果。
5. **动作回传。** B 下发允许的动作，A 按真实状态推进。作业结束发 action.finished，duration_ticks 仅累计实际作业步。THERMAL 和 READ 必带 reading、unit 及来源采样的 cause_seqs，其他动作有读数时单位随附。A 提供同轮结果给 B 更新进度。B 以实际完成事实推进时序，C 通过 task_id 和 step 回查目标及对应设备。温度读数以 °C 记录。

### C 的浏览器接口

统一前缀 `/api/v1`，下表的 `/runs/{r}` 均须校验场景和运行归属。POST 写入使用幂等键并记录主体，消息内容有误 422，未登录 401，已登录越权 403，版本冲突 409。已接收的异步操作返回 202 和追踪键，界面显示待执行，不能提前显示成功。

| 路径 | 用途 |
|---|---|
| `POST /sessions`、`DELETE /sessions/current`、`GET /me`、`GET/POST /users`、`PATCH /users/{id}` | 登录、注销、当前角色、管理员维护用户。 |
| `GET /scenes`、`GET /scenes/{id}`、`POST /runs`、`GET /runs/{r}` | 场景清单及详情、创建、读取运行元数据与初始场景。 |
| `POST /runs/{r}/plans`、`POST /runs/{r}/plans/{id}/confirm` | 请求 B 分解，返回只读版本。确认传 revision 和预览所用规则版本，服务端按已存副本生成 CONFIRM_PLAN。 |
| `POST /runs/{r}/commands`、`GET /runs/{r}/commands/{id}` | 控制与结果。外部不可伪造 INSTALL_ROUTE、SWITCH_RULES、CONFIRM_PLAN。专用入口产生内部命令。 |
| `GET /runs/{r}/events`、`GET /runs/{r}/replay`、`GET /runs/{r}/alarms/{seq}/causes` | 分页事件、时间或 seq 定位、完整前因图。返回所用水位和场景/规则版本。 |
| `GET /runs/{r}/alarms`、`POST /runs/{r}/alarms/{seq}/ack` | 筛选及确认。聚合条目展开到原始序号，批量操作明确列出每个对象。 |
| `GET /rules/{version}`、`POST /rules`、`GET /audit` | 读取历史规则、提交新版本和查询审计。B 负责校验编译，A 记录实际切换，失败维持旧版。 |
| `POST /runs/{r}/reports`、`GET /reports/{id}`、`GET /reports/{id}/file?format=md或docx` | 固定截止序号和审计截止点生成两种报告，预览与下载核对相同报告 ID。 |
| `WS /api/v1/stream` | 登录后订阅整次运行，消息种类见第 5 节。 |

## 3　仿真步、任务与故障

1. **外部队列。** 运行器收件时分配 input_seq，记录请求时的 expected_tick 和实际生效边界。普通控制的 expected_tick 是调用端已知步，未来步拒绝，滞后请求以最新状态复核，真正生效步回传。ESTOP 不因画面滞后而拒绝。规划结果须额外核对起点、版本、任务及路径有效性，过期丢弃并重新规划。输入顺序与墙钟到达时刻分开保存。
2. **控制阶段。** 在已提交 Sₙ 上串行处理控制。READY→START→RUNNING，RUNNING→PAUSE→PAUSED，PAUSED→RESUME→RUNNING。暂停时处理命令，STEP 恰推进一步后保持暂停。SET_SPEED 只改变外层调度。TERMINATE 结束运行。ESTOP 在当前边界锁存、速度归零和位置冻结，覆盖同批运动，暂停期间也有效。RESET_ESTOP 需故障已清除且 B 复核通过，RESUME_MISSION 再续巡。
3. **执行阶段。** 对 n+1 步先处理故障及心跳，锁定规则版本。B 读取当前真实位姿、最新测量、估计轨迹与拟执行线段，先判断再执行。新规则在边界原子切换，失败保留上版。待确认计划版本改变须重新确认。执行中规则变化先停下复核，路径失效重算。重规划不自动改变已确认动作。
4. **模型阶段。** A 执行允许的位移或作业，生成同一状态版本上的到期观测。设备每步重算温度，过热项自生效步起每步累加 0.5°C。失联从第一个缺失心跳步计 1，第 15 步移动前判离线并停机。驱动故障禁止位移，漂移只影响估计。故障解除与急停解除分开记录。B 根据新事实生成决策和告警，A 负责硬故障状态及兜底停车。B 负责安全规则告警，A 负责驱动故障、通信离线和运行器异常告警。同一事故用 cause_seqs 关联，C 不重复造告警。
5. **提交阶段。** 按控制输入、故障事实、前置决策、执行状态、采样、任务变化、后置决策和告警、tick.end 的因果顺序稳定写入。同阶段按 input_seq、对象 ID、规则 ID、局部序号稳定排序，因果父项先写。传感器按采样步对齐。初值在 tick 0 提供，里程计每步，设备温度、位姿电量每 5 步，环境每 10 步。控制批可以同刻提交，无物理步时不发 tick.end。首个读数不足时安全等待。
6. **异常优先级。** 急停锁存与硬故障 > 规则急停 > 拦截 > 纠偏 > 允许。速度取所有适用上限的最小值。校验异常、失效或超时一律停车并留痕。步外监护在运行器无响应时冻结显示并禁止继续发运动，恢复前显式重新同步。仿真进程内的物理循环不读取墙钟。耗时由外层测量，超时结果固化为输入。
7. **证据。** 归档场景副本、种子及子流分配、外部输入、模型结果、计划确认、规划结果、生效步、超时与规则版本。A 离线单测可固定 B 动作。整链复现要重新执行 B 逐步判断并比较实际输出。固定逻辑 run_id 在独立目录连续跑三次，逐条全字段比较。审计时间、性能时间和进程 PID 不进规范事件。C 回放不调用模型、不重新推演物理。

## 4　B 的安全语义与 A/C 依赖

以下数值只用于任务书规定的仿真场景。B 将其存入版本化 JSON 数据并定义 Schema、语义校验与热加载流程。A 和 C 都读取同一份有效配置。

| 电压 kV | 10 | 35 | 110 | 220 | 500 |
|---|---:|---:|---:|---:|---:|
| 设备外缘安全距离 m | 0.70 | 1.00 | 1.50 | 3.00 | 5.00 |
| 默认加 0.20 m 缓冲后的规划界限 m | 0.90 | 1.20 | 1.70 | 3.20 | 5.20 |

- 真实点及拟执行整段都要检查，禁区含边界。规划避开禁区和安全距离加缓冲的区域。观测漂移可触发保守纠偏，不得把估计越界写成真实越界。110 kV 及以上设备外缘距离 ≤5 m 时进入前必须开启高压巡检模式，A 将实际速度上限设为 0.5 m/s。B 决定准入，A 硬限速，C 展示原因。
- 湿度 >80% 拦截 THERMAL、PHOTO，电量 <20% 拒绝新任务。按同一设备、同一作业上下文记录 VERIFY→GROUND→UNGROUND→RESTORE，前置动作须实际完成。任务接受前检查顺序，执行时再检查实际状态。模拟电量返航后以 ≥80% 为自动恢复资格，仍要复核剩余步骤。
- GOTO 指向任务点或充电桩，DOCK、CHARGE 指向充电桩，其他动作指向支持该动作的任务点。步骤从 1 连续编号。模板按识别到的目标顺序产生移动与动作，缺失、歧义或不可达须返回可解释错误。计划 ID 与 task_id 对应，revision 随内容变化递增。分解超时 10 秒、不可用或最多两次非法重试耗尽即降级。人工确认之后继续校验，确认无权跳过规程。
- A* 使用 0.5 m 栅格、距离加转弯代价、二叉堆开放集和稳定平局顺序。0.1 m 为验收路径采样间距。起终点到栅格的连接段同样检查。执行中前瞻 25 步，遇险减速、改道或停机。到点按首次达成的任务步骤计一次，动作计时按仿真步，断点恢复不重复耗电或重复到点。
- B 的每次规则判断生成 safety.decision，包括通过、拦截、纠偏、急停。用 rule_id、rules_version、metric、value、limit、unit、reason 和 action 说明理由。布尔条件用 0/1，复杂证据追到相关事件。每次新事实或组内序号引用由 A 解析。B 另存完整规则说明，C 展示规则生效时的版本。
- 过热告警起算点原件未细化。联合用例把设备初温设在规则阈值附近，使注入后 10 步内可真实触发。分别记录注入步、首次越阈步与告警步，两段时延均报告。禁止为了出告警虚构越阈。默认使用仿真真值作本用例的阈值判据，另展示含噪遥测，阈值从测试规则版本读取。

## 5　存档、传输与历史

**唯一事实来源。** A 按 (scene_id,run_id) 分文件夹，写有效场景、输入日志、事件 JSONL 和版本清单。SQLite 本地索引保存运行、seq、类型、时间、偏移与长度。建立 (run_id,seq)、(run_id,type,sim_time_ms,seq)、(run_id,sim_time_ms,seq) 索引，run_id 全平台唯一。写入完整批次并持久化后再提交索引与连续水位 H。每个完整批次在独立追加清单记录首尾 seq、文件边界与完整性校验值，先持久化清单再提交水位。只读取已提交范围。C 只读接口从同一事务取得 H 和分页边界。

**崩溃与重试。** 断电后从完整批次清单恢复，损坏尾部先隔离，缺索引从 JSONL 和批次清单重建。中段损坏停发，禁止跨缺口发布。命令有记录无结果时按原 ID 对账，不能重复执行。C 的命令发件箱与审计入同一数据库事务，消费投影和消费游标同事务，重启从连续游标补齐。API 控制通道丢失时运行器安全暂停并持久化记录，确认旧写者退出或释放锁后才恢复。浏览器断网只触发该会话续传。

**WebSocket 消息**　每次连接与重新订阅都校验身份和场景权限。首版传输 JSON，按完整运行订阅。下表记作“消息名 + 字段”，实际传输在同一对象中用 op 表示消息名，如 `{"op":"SUBSCRIBE","scene_id":"S01","run_id":"demo-block","last_seq":5}`。

| 方向 | 消息 | 语义 |
|---|---|---|
| 浏览器→C | `SUBSCRIBE {scene_id,run_id,last_seq}` | 从零开始或携带已连续应用的序号。非法跨运行游标拒绝，超出 H 重新同步。 |
| C→浏览器 | `READY {run_id,through_seq}`，`EVENTS {run_id,from_seq,to_seq,items}` | 先补发 (last_seq,H]，再从 H+1 追赶。批内两端含端点，items 为连续原始事件。 |
| 浏览器→C | `ACK {run_id,last_seq}` | 只确认已连续应用的记录，遇到缺口停在缺口前。 |
| C→浏览器 | `DEGRADED {run_id,after_seq,through_seq,reason}`，`RECOVERED {run_id,last_seq}` | 缓冲满时丢弃可重取的快照副本，保留变更，改走按游标补发。紧急告警可另发提示，提示不推进 seq。 |
| 双向 | `PING/PONG`，`ERROR {code,reason}` | 传输保活、权限过期和错误均在流外处理。 |

C 为每个运行维护独立投影，规范事件沿用 A 序号。重连桥接用可重读存档，按键幂等处理重发。正常五端必须直接比较收到的原始序列，另测断线、慢端退化与追平。新开页面可获取截至 s 的快照并从 s+1 订阅，完整序列验收从 0 开始。

**回放。** C 的快照至少带 scene_id、run_id、schema_version、through_seq、tick、场景和规则版本、设备、机器人、传感器最后值和采样步、路径、任务队列、告警状态、轨迹分段索引及引用的计划版本。首版每 500 条完整事件生成一次派生快照，实验比较 200/500/1000。目标为 q 时选最近的 s≤q，应用 (s,q]。回放单步默认推进一个事件，另提供跳到下一 tick.end。时间轴按仿真时间，告警详情可精确到 seq。按类型筛选仅改变展示。前端虚拟列表和分段轨迹按需加载，连续拖动只采纳最新请求。保留独立实时游标，退出回放后切回最新真实状态。

**报告与追因。** 以 run_id、through_seq 和 audit_cutoff 固定范围。到点统计 point.reached，告警统计 alarm.raised，拦截统计 verdict=BLOCK 的 safety.decision。按原始事件键去重，不按界面聚合行或任务数统计。通过关联 ID 获取动作及传感器读数、到点、异常和规则依据。人工确认按审计截止点合并，历史事实不被改写。告警逆向遍历 cause_seqs，按键去重，引用缺失显式显示证据缺口。时间相近无直接引用的记录只列为同期事件。
