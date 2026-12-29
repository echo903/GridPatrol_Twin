# 附件 A · 02A 仿真引擎与查询

[返回主契约](README.md) · [数据定义](platform.schema.json) · [联调用例](../../integration/README.md)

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
| `validate(scene) → Issue[]`，`create(scene, run_id, rules_version) → Status` | seed 来自 scene。失败不创建半成品运行。成功持久化元数据并生成 run.created。 |
| `start()`、`pause()`、`resume()`、`set_speed(factor)`、`step()`、`terminate()`、`inject_fault(target,fault,enabled)` | 均映射到统一命令入口，返回 Receipt。纯模块可直接用内存适配器测试。生产环境经授权通道调用。 |
| `submit(Command) → Receipt` | Receipt = run_id、command_id、input_seq、effective_tick、status。ACCEPTED 表示输入已存档，应用结果看 command.result。拒绝返回原因。相同运行内相同键和内容返回原结果，键同内容异报冲突。 |
| `observe() → Observation` | 只读观测含当前步、下一步、scene_id、rules_version、Robot、按 ID 排序的设备真值、最新传感器值及采样步、通信缺失步数、活动故障、确认计划/进度、剩余路径和相关事实引用。禁止用 1 Hz 位姿消息代替逐步观测。 |
| `advance(approved_action) → StateDelta + EngineDraft[]` | A 计算一次 200 ms 物理步及到期观测。只接收经过裁决的动作，仍执行物理限幅、故障和急停锁存。纯模块无网络、数据库或 Web 依赖。 |
| `subscribe(after_seq) → EventIterator` | A 通过适配器暴露有序订阅。C 跨进程使用同语义的只读库按水位拉取，不在仿真线程等待网络发送。 |
| `watermark(run) → H`、`read_events(run, after_seq, through_seq, limit) → Page` | 读取 (after_seq, through_seq]，through_seq ≤ H。Page 含 items、next_cursor、through_seq、has_more。默认每页 200，最大 1000。 |
| `query_events(run, types, from_ms, to_ms, cursor, limit, through_seq) → Page`、`export(query) → JSONL 流` | 区间 [from_ms,to_ms)，按 (sim_time_ms,seq) 稳定升序，游标绑定筛选条件和截止水位。大结果流式导出。支持不传类型和场景内多次运行的隔离。 |
| `locate(run, sim_time_ms, through_seq) → seq`、`get(run,seq) → Event` | 时间定位返回不晚于目标的最后一条，空前缀为 0。越界拒绝或 UI 限制到合法范围。按序号精确查看同一仿真时刻的中间事实。 |
| get_run_manifest(run_id) → RunManifest | 持久化只读适配器返回指定运行的有效场景全文、场景版本、初始规则版本与契约修订标识。清理后返回 ARCHIVE_GONE。 |
| get_rules(run_id, rules_version) → RuleBundle | 在该运行归档中获取已生效的不可变规则，由 02B 解释。 |
| list_runs(cursor, limit) → RunPage | 从持久化清单分页发现全部运行，含已终止、异常及已清理条目。首请求 cursor=null，固定枚举范围，按创建顺序稳定翻页。末页 next_cursor=null。 |
| get_run_status(run_id) → Status | 原子读取运行模式、tick、可读进度、终止进度及确认位置。运行器退出后仍可查询。 |
| command_status(run_id, command_id) → CommandStatus | 返回 receipt 和 result。未应用时 result=null，否则为同运行、同命令、同输入序号的 command.result 完整事件。 |
| snapshot(run_id, through_seq) → EngineSnapshot | 返回不晚于目标的最近已提交边界 s。无可用快照时从场景与存档重建或明确报错。 |
| ack_persisted(run_id, contiguous_seq) → Status | 受信任的 03C 后端确认已提交的连续前缀，按运行持久保存。详见[附件 D](event-lifecycle.md)。 |

### 进程协议

标准输入输出为 UTF-8 单行 JSON，诊断写 stderr。请求用 {id,op,body}，响应为 {id,ok:true,body} 或 {id,ok:false,error}。id 为一次通信的非空字符串，命令重试仍沿用原 command_id。下表列出 body。通道仅限授权的服务适配器。持续排空输出，控制与回执不可丢弃，单行建议上限 1 MiB。按请求 id 找到原 op 后再校验响应体类型及业务标识，未知 id 不应用。只读查询由可独立打开档案的适配器提供。运行进程离线时由同一存档服务处理状态查询和确认，按运行加锁，只有 02A 有权更新其元数据。

| op | 请求体 | 成功响应体 |
|---|---|---|
| CREATE | scene、run_id、rules_version | Status |
| SUBMIT | 完整 command 对象 | Receipt |
| STATUS | run_id | Status |
| COMMAND_STATUS | run_id、command_id | CommandStatus |
| LIST_RUNS | cursor、limit | RunPage |
| ACK_PERSISTED | run_id、contiguous_seq | Status |

分页输入 cursor 的首值为 null。PROGRESS 通知只带 op、run_id、tick、through_seq，可合并。ROUTE_NEEDED 见[附件 B](planning-api.md)。通知丢失从持久状态补取。普通 Page 的 next_cursor 为不透明字符串或 null，连续补读可直接用本页最后一条 seq 继续，禁止将筛选游标用于连续补读。limit 为 1–1000，省略取 200。

### 失败约定

Error 对象含 code、reason、retryable。字段校验错误带 path，取 JSON Pointer。命令可识别时附 command_id。未接收的请求直接返回 Error，无输入序号。已接收的命令即使最终拒绝也要写 command.result。超时后先按键查回执，原键原内容重试。HTTP 层按[附件 C](monitoring-api.md)映射。

| 类别 | code | 处理 |
|---|---|---|
| 输入和版本 | INVALID_SCENE、INVALID_COMMAND、INVALID_CURSOR、INVALID_STATE、VERSION_CONFLICT、COMMAND_CONFLICT、UNKNOWN_VERSION | 修正请求或重新同步。 |
| 查找与权限 | REPORT_NOT_FOUND、PLAN_NOT_FOUND、USER_NOT_FOUND、SCENE_NOT_FOUND、RUN_NOT_FOUND、EVENT_NOT_FOUND、COMMAND_NOT_FOUND、COMMAND_PENDING、UNAUTHENTICATED、FORBIDDEN | 核对作用域、身份与标识。COMMAND_PENDING 允许稍后按键重查。 |
| 归档 | ARCHIVE_UNAVAILABLE、ARCHIVE_GONE、ACK_OUT_OF_RANGE、ACK_REGRESSION | 暂不可用时稍后补读，已清理不能重试，越界或回退时停止并对账。 |
| 规划与运行 | RULE_COMPILE_FAILED、ROUTE_NOT_FOUND、GUARD_TIMEOUT、INTERNAL_ERROR | 记录可追溯原因，执行侧保持安全停止。 |

只对明确可恢复的暂时性错误返回 retryable=true。业务规则拦截须保存决策证据。

## 3　仿真步、任务与故障

1. **外部队列。** 运行器收件时分配 input_seq，记录请求时的 expected_tick 和实际生效边界。普通控制的 expected_tick 是调用端已知步，未来步拒绝，滞后请求以最新状态复核，真正生效步回传。ESTOP 不因画面滞后而拒绝。规划结果须额外核对起点、版本、任务及路径有效性，过期丢弃并重新规划。输入顺序与墙钟到达时刻分开保存。
2. **控制阶段。** 在已提交 Sₙ 上串行处理控制。READY→START→RUNNING，RUNNING→PAUSE→PAUSED，PAUSED→RESUME→RUNNING。暂停时处理命令，STEP 恰推进一步后保持暂停。SET_SPEED 只改变外层调度。TERMINATE 结束运行。ESTOP 在当前边界锁存、速度归零和位置冻结，覆盖同批运动，暂停期间也有效。RESET_ESTOP 需故障已清除且 B 复核通过，RESUME_MISSION 再续巡。
3. **执行阶段。** 对 n+1 步先处理故障及心跳，锁定规则版本。B 读取当前真实位姿、最新测量、估计轨迹与拟执行线段，先判断再执行。新规则在边界原子切换，失败保留上版。待确认计划版本改变须重新确认。执行中规则变化先停下复核，路径失效重算。重规划不自动改变已确认动作。
4. **模型阶段。** A 执行允许的位移或作业，生成同一状态版本上的到期观测。设备每步重算温度，过热项自生效步起每步累加 0.5°C。失联从第一个缺失心跳步计 1，第 15 步移动前判离线并停机。驱动故障禁止位移，漂移只影响估计。故障解除与急停解除分开记录。B 根据新事实生成决策和告警，A 负责硬故障状态及兜底停车。B 负责安全规则告警，A 负责驱动故障、通信离线和运行器异常告警。同一事故用 cause_seqs 关联，C 不重复造告警。
5. **提交阶段。** 按控制输入、故障事实、前置决策、执行状态、采样、任务变化、后置决策和告警、tick.end 的因果顺序稳定写入。同阶段按 input_seq、对象 ID、规则 ID、局部序号稳定排序，因果父项先写。传感器按采样步对齐。初值在 tick 0 提供，里程计每步，设备温度、位姿电量每 5 步，环境每 10 步。控制批可以同刻提交，无物理步时不发 tick.end。首个读数不足时安全等待。
6. **异常优先级。** 急停锁存与硬故障 > 规则急停 > 拦截 > 纠偏 > 允许。速度取所有适用上限的最小值。校验异常、失效或超时一律停车并留痕。步外监护在运行器无响应时冻结显示并禁止继续发运动，恢复前显式重新同步。仿真进程内的物理循环不读取墙钟。耗时由外层测量，超时结果固化为输入。
7. **证据。** 归档场景副本、种子及子流分配、外部输入、模型结果、计划确认、规划结果、生效步、超时与规则版本。A 离线单测可固定 B 动作。整链复现要重新执行 B 逐步判断并比较实际输出。固定逻辑 run_id 在独立目录连续跑三次，逐条全字段比较。审计时间、性能时间和进程 PID 不进规范事件。C 回放不调用模型、不重新推演物理。

## 控制批次与重算

在每个已完成边界，按单写者截取当时已入队的 input_seq 上界。归档 batch_id、截点、起始 tick、顺序和每条实际生效边界，重算复用这些记录。相同 tick 可有多个控制批。先扫描本批 ESTOP 并锁存停车，本批解锁或续巡拒绝。再按输入序号处理，首个 TERMINATE 之后的已收命令统一记 REJECTED，新命令拒收。暂停时每个获准 STEP 串行推进一步，即便在急停锁存中也仅推进时钟与观测，位置不变。例：暂停于 tick 8，同批 STEP、STEP、ESTOP 时先锁存，两个步结束于 9 和 10，最终仍暂停。命令结果的 tick 取指令实际应用前的步边界，ESTOP 的锁存覆盖整个批次，命令结果仍按输入顺序登记。输入到达只影响批次划分，不在物理步读取墙钟。


入队仅分配 input_seq 并持久化请求。尚未安排到具体步边界时，外层可返回 202 和追踪键，不能伪造最终 Receipt。此时按键查询返回可重试的 COMMAND_PENDING，原键重试不重复入队。处理到该命令时才将当前 tick 固化为 effective_tick 并发布 Receipt。随后将应用结果与同一边界关联，STEP 的结果仍标注推进前的 tick。示例中两个 STEP 的 effective_tick 分别为 8、9，ESTOP 的命令结果记在 10，批首安全锁存不等于重复执行。已发布回执不可重写。
