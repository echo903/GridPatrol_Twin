# 附件 B｜规划与安全校验接口（v0.3 待签）

[主契约](../仿真引擎接口契约.md) · [仿真接口与错误](engine-api.md) · [交换 Schema](platform.schema.json)

| 签名 | 调用方、输出与失败行为 |
| --- | --- |
| `decompose(text, scene_summary, provider) → PlanPreview` | 03C 发起；摘要仅含设备、任务点、充电桩、动作目录。返回 plan、步骤说明、来源、重试数、降级原因；不可用时返回明确错误或按任务书模板降级，不直接下发。 |
| `compile_rules(document) → RuleBundle 或 Issue[]` | 03C 授权调用；02B 校验结构和语义，输出不可覆盖的规则版本和说明；失败保留旧版。 |
| `precheck(plan, observation, rules) → Decision[]` | 运行适配器在人工确认后、下发前调用；逐步给判定和证据，一步 BLOCK 即整份不下发，记录结果。 |
| `plan_route(scene, start, target, rules, revision) → RouteResult` | 03C 适配器在步外调用；返回路径或失败、任务/步骤、基准步、起点及规则和计划版本。失败不进入运动。 |
| `propose(observation, rules) → Candidate 或 null` | 逐步运行器调用；按已确认任务生成候选，无任务返回 null。 |
| `guard(observation, candidate, rules, horizon=25) → GuardResult` | 逐步运行器同步调用，返回获准/修正动作、判定草稿和断点；超时、非法或无有效结果则安全等待并留痕，不复用上一动作。 |
| `after_step(observation, applied, drafts, rules) → Draft[]` | 逐步运行器用实际执行结果和新采样调用，生成任务进度及后置判定；不能补批本步运动。 |
| `checkpoint(task_id) → ResumePoint` | 运行适配器用于续巡；记录计划版本、首个未完成步骤、已到点/已计费标记、已完成动作、剩余作业步及路径版本。恢复先校验再规划。 |

## 步边界值对象

- `Observation`：`scene_id,run_id,tick,next_tick,rules_version,robot,devices,samples,missing_heartbeats,faults,mission,refs`。设备按 ID 稳定遍历；样本保留采样步；任务空闲时 `mission=null`，否则含 `plan,step,status,remaining_ticks,path,path_index`。静态几何来自运行的只读场景。
- `Candidate`：`task_id,step,action,target,speed_mps,heading_rad,hv_mode,remaining_ticks,segment,forecast`。`segment` 为始末两点；`forecast` 为随后 25 步预测终点，提前停止以停点填满。`GuardResult` 含 `approved,drafts,checkpoint`；`approved=null` 不位移且不推进作业，但模型照常更新环境、故障和采样。
- `Draft`：`local_id,source,type,entity_id,payload,parents`；父项为已有同运行 `seq` 或同批更早 `local_id`。02A 解析并提交；缺父或循环禁止提交该批。02B 的规则裁决要给出版本、约束、实测值、限值、单位、理由与动作。最终负载按 Schema 校验。

## 跨进程路径及版本交接

人工确认仅生成 `plan.confirmed`；通过预检并产生 `task.changed` 的 `QUEUED` 或 `PAUSED` 后，02A 发 `ROUTE_NEEDED {run_id,request_seq}`。漏通知可由 `STATUS.pending_route` 补取：`request_seq,task_id,step,revision,based_on_tick,rules_version,start,target`，无请求为 null。03C 按请求去重调用规划，`INSTALL_ROUTE.args` 回传关联字段与 `path`。02A 复核运行、请求、起点、目标、计划与规则版本及当前故障；首末点容差候选为 0.000001 m。失效则拒绝并按需重规划，空路径表示无路，不得运动。

规则由 02B 维护、编译和版本化，02A 在步边界原子切换并归档，失败保留旧版。03C 以 `rules.changed` 更新实际运行版本。动作按真实完成事实记账；`action.finished` 的作业时长只计实际作业步，`THERMAL` 和 `READ` 读数带单位及采样前因。安全阈值由任务书和签署对应的规则版本提供，本附件不重设阈值。
