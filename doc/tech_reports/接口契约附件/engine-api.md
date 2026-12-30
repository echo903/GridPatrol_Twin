# 附件 A｜仿真引擎接口（v0.3 待签）

[主契约](../仿真引擎接口契约.md) · [事件生命周期](event-lifecycle.md) · [交换 Schema](platform.schema.json)

下列为逻辑签名。除列出的 worker 操作外，不约定每个方法都有独立的进程消息。跨边界接收后校验结构、归属、引用和状态，返回独立只读值。

| 接口 | 调用与结果 |
| --- | --- |
| `validate(scene) → Issue[]` | 02A 对外提供结构、几何、引用校验。空列表表示通过。 |
| `create(scene, run_id, rules_version) → RunHandle` | 外层分配全局唯一 ID；02A 验证并锁定场景种子和规则版本，持久化元数据，成功后提交 `run.created`，返回标识和初始状态访问入口。 |
| `submit(command) → Receipt` | 命令采用候选 Schema；运行、暂停、恢复、单步、变速、终止及故障控制统一调度。执行结果另查，不复用回执状态。 |
| `status(run_id, command_id?) → Status` | 查询运行模式、tick、`H`、可选命令回执及最终结果；终止后可读 `T`，其具体线字段待签。 |
| `observe(run_id) → Observation` | 给 02B 的逐步只读视图，字段见附件 B；不能用浏览器遥测替代。 |
| `advance(approved_action) → StateDelta + Draft[]` | 运行器调用，执行一个 200 ms 物理步及到期采样；仅使用本步裁决，仍执行硬故障、限幅及急停约束。 |
| `snapshot(run_id, through_seq) → EngineSnapshot` | 返回不超过请求上界的可提供前缀，声明实际截止序号；不支持的历史前缀明确报错，不保证任意历史点都物化。至少含运行/场景身份、实际 `through_seq`、时刻、规则版本、设备和机器人状态及传感器采样步。 |
| `watermark(run_id) → H` | 已提交连续上界。 |
| `read_events(run_id, after_seq, through_seq, limit) → Page` | `(after_seq, through_seq]` 按 seq 返回连续页，`through_seq≤H`。Page 逻辑字段 `items, next_cursor, through_seq, has_more`；默认 200、上限 1000。 |
| `query_events(run_id, filter, cursor, through_seq, limit) → Page` | 类型可选，时间 `[from_ms,to_ms)`，按 `(sim_time_ms,seq)` 升序。游标绑定运行、筛选条件和截止序号。 |
| `locate(run_id, sim_time_ms, through_seq) → seq` | 返回截止前不晚于目标时间的最后一条（同一时刻取最大 seq）；空前缀返回 0。 |
| `get(run_id, seq) → Event` | 按运行及序号精确读取，只返回已提交记录；固定前缀的调用者只请求前缀内序号。 |
| `export(run_id, filter, through_seq) → JSONL 流` | 同筛选及固定前缀口径，流式返回，不一次载入全部。 |

## 控制与工人进程

`Receipt` 逻辑包含 `run_id, command_id, input_seq, effective_tick, status`。`ACCEPTED` 仅在输入持久化后返回；入口拒绝走错误响应，不承诺分配输入号，也不等于已接收命令的最终 `REJECTED`。终止后拒绝新命令；相同已受理命令的重试仍可按存档查询。`PAUSED` 可处理合法控制，不进行隐式物理推进；`STEP` 推进一步仍保持暂停。全部命令种类和 `args` 引用候选 Schema。

UTF-8 单行 JSON：请求 `{id,op,body}`，成功 `{id,ok:true,body}`，失败 `{id,ok:false,error}`；诊断走 stderr。`CREATE` 携带 `scene,run_id,rules_version`，`SUBMIT` 携带完整 Command，`STATUS` 携带 `run_id` 和可选 `command_id`。`PROGRESS` 是异步提示，字段 `run_id,tick,through_seq`，可合并。路径通知及补取见附件 B。建议单行上限 1 MiB，签署前用共享场景验证实际大小。私有 worker 仅接受受信适配器调用。

## 统一错误候选

`error` 包含 `code`、`reason`、`retryable`，字段错误附 JSON Pointer `path`；能确定命令身份时附 `command_id`。`retryable` 表示在同一请求条件下可重试，不表示调用方可以跳过对账或换键重复执行。

| 类别 | 候选错误码 |
| --- | --- |
| 输入与状态 | `INVALID_SCENE`、`INVALID_COMMAND`、`INVALID_STATE`、`VERSION_CONFLICT`、`COMMAND_CONFLICT` |
| 对象、游标与存档 | `RUN_NOT_FOUND`、`EVENT_NOT_FOUND`、`INVALID_CURSOR`、`ARCHIVE_UNAVAILABLE` |
| 规划和校验 | `RULE_COMPILE_FAILED`、`ROUTE_NOT_FOUND`、`GUARD_TIMEOUT` |

回执、状态、观测、快照和错误的附加机器可读定义，须与样例及边界测试一起冻结。不得自由添加到现有交换对象中。
