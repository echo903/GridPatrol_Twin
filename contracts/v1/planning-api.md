# 附件 B · 02B 规划与安全校验

[返回主契约](README.md) · [数据定义](platform.schema.json) · [联调用例](../../integration/README.md)

## 对外接口

| 接口 | 行为 |
|---|---|
| `decompose(text, scene_summary, provider) → PlanPreview` | 返回 plan、可读步骤、来源、重试次数和降级原因。摘要只含设备、任务点、充电桩与动作目录。模拟提供者沿用统一接口，另存 provider=MOCK，不新增第三种 plan.source。 |
| `compile_rules(document) → RuleBundle 或 Issue[]` | B 独立维护规则文件及其 Schema。通过结构及语义检查后输出不可变版本。C 只使用 B 返回的有效版本、距离、缓冲带与规则说明。 |
| `precheck(plan, observation, rules) → PrecheckResult` | 确认后、下发前检查完整计划。任一步 BLOCK 则整份计划不下发，blocked_step 取首个违规步骤，通过时为 null。drafts 按检查顺序引用确认计划及必要证据，记录命中的 step、规则依据和拒绝原因。通过也记录。 |
| `plan_route(scene, pending_route, rules) → RouteResult` | 步外计算。返回 path、task_id、基准步、场景/规则/计划版本、起点、失败原因。运行适配器确认有效性后才生成 INSTALL_ROUTE，期间安全等待。 |
| `guard(observation, candidate, rules, horizon=25) → GuardResult` | 同步纯函数。输出 approved、drafts 和 checkpoint，决策、任务变化与告警放入 drafts。动作含 step、target、目标速度、朝向、作业种类与剩余步数。候选动作需匹配已确认任务。无有效结果不得沿用上一步运动。 |
| `checkpoint(task_id) → ResumePoint` | 保存确认计划版本、首个未完成步骤、已到点/已计费标志、已完成动作、剩余作业步和路径版本。解除异常后重新校验、重新规划，再恢复。 |
| `after_step(observation, applied, drafts, rules) → PlannerDraft[]` | B 读取刚完成的物理步、实际执行结果和新采样，生成任务进度、过热等后置判断及告警。不能在此补批本步已经执行的运动。 |

**A 与 B 的逐步交接。** Observation 的字段为 scene_id、run_id、tick、next_tick、rules_version、robot、devices、samples、missing_heartbeats、faults、mission、refs。robot 用 Schema 的 robot，devices 按设备 ID 映射到 device.state 负载，samples 按对象 ID 和传感器名取最新 sensor.sample 负载，faults 为启用中的 target、fault 对列表。mission 空闲时为 null，执行时包含 plan、step、status、remaining_ticks、path、path_index。refs 保存引用过的事件号。静态几何由 get_run_manifest 获取。规则切换后，已确认计划保留原版号，复核裁决引用实际生效的新版本及切换事件。不得用计划的旧版号冒充当前规则。

候选动作由 B 的 `propose(observation, rules) → Candidate` 生成，字段为 task_id、step、action、target、speed_mps、heading_rad、hv_mode、remaining_ticks、segment、forecast。segment 是始末两个坐标，forecast 是随后 25 步的预测终点序列，提前停止则用停点填满。无任务时返回 null，A 仍更新采样、故障和环境，B 仍做适用判断。GuardResult 返回 approved、drafts 和 checkpoint，approved 为允许或修正后的候选动作，null 表示本步零位移且不推进作业。A 校验适用限速与几何一致性，不能自行放宽 B 的限制。

Draft 分为 EngineDraft（A）与 PlannerDraft（B）。after_step 的 drafts 输入包含已生成的 A 和 B 草稿，父引用可指向其中的同批新事实。guard 和 precheck 只产出 PlannerDraft。两类草稿字段固定为 local_id、source、type、entity_id、payload、parents。parents 每项为 `{"seq":整数}` 或 `{"local_id":"同批更早草稿标识"}`。按显式依赖先后写入，环或找不到父项则整批拒绝并暂停。来源固定由 B 给出 route.changed、task.changed、safety.decision，alarm.raised 按报警归属划分，其他规范事件由 A 出具。A 对真实发生的每次状态变化写入足以还原状态的完整负载。接收时按 Schema、引用关系和版本分层校验。

### 跨进程交接细则

1. **确认与准入分开。** CONFIRM_PLAN 的 APPLIED 只表示指定计划版本已由人确认。C 收到 plan.confirmed 显示“已确认，等待校验”，收到 task.changed 的 BLOCKED 才显示“已拦截”，以 ACTIVE 作为执行依据。相同任务不同版本按 plan_id、revision 识别。执行期间不得静默替换版本。规则版本 R1 和机器人编号 R1 属于不同字段，不可互作外键。
2. **请求路径。** 任务通过预检后，B 给出 QUEUED 或 PAUSED 的 task.changed 作为规划依据。A 提交后经管道通知 C，消息为 `{op:"ROUTE_NEEDED",run_id,request_seq}`。request_seq 指向该事件。C 可用 STATUS 的 pending_route 字段补取未完成请求，字段含 request_seq、task_id、step、revision、based_on_tick、rules_version、起点 start 和目标 target。无请求时为 null。C 读取该运行场景，调用 B 的步外入口，原样带回请求标识。每次重规划都生成新依据，重复通知只计算一次。
3. **安装路径。** INSTALL_ROUTE 的 args 必须含 task_id、revision、step、request_seq、based_on_tick、rules_version、path。与当前待处理请求逐项比对，路径首点等于冻结起点，末点为任务目标，坐标误差容许 0.000001 m。允许等待期间仿真步增加，但位置、计划、步骤、故障和规则必须仍有效。失效则拒绝，清除旧请求并按需重规划。无路时同一请求以空路径上报失败，任务暂停并产生带原因的裁决，绝不进入运动。示例片段省略步外握手。
4. **规则分发。** C 授权后调用 B 编译，B 将验证通过的只读规则文件按唯一版本写至本地共享卷，禁止覆盖。A 通过 B 的加载入口按版本读取并在运行中归档。只有 rules.changed 生效后 C 才更新正在运行的图层。C 的管理界面显示待生效、已生效、失败三种结果。
5. **动作回传。** B 下发允许的动作，A 按真实状态推进。作业结束发 action.finished，duration_ticks 仅累计实际作业步。THERMAL 和 READ 必带 reading、unit 及来源采样的 cause_seqs，其他动作有读数时单位随附。A 提供同轮结果给 B 更新进度。B 以实际完成事实推进时序，C 通过 task_id 和 step 回查目标及对应设备。温度读数以 °C 记录。

## 安全语义与 A/C 依赖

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

## 数据约束

Observation 在已提交步 n 读取，next_tick=n+1，samples 是按实体 ID、传感器名称两级索引的末次采样负载，refs 为同运行历史序号数组。pending_route.target 为目标点 ID，start 为二维坐标。获准动作须匹配 mission 的计划和步骤，空闲时 approved=null。GuardResult 中 checkpoint 为空或为 ResumePoint。多个草稿按数组顺序依赖，先生成父项。drafts 中的 payload 和 source 遵循 event 对应分支，local_id 在单批内唯一。

规则拦截、停车或无有效裁决时 approved=null。执行期间每次发布非空动作均须有对应的通过或可执行纠偏裁决。实际推进前由 A 校验任务、当前步、规则和路径，复核失败立即保持静止。异常优先级及执行顺序见[附件 A](engine-api.md)。
