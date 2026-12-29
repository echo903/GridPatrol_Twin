# 02A 仿真内核实现计划

## 仓库研究结论

**当前代码基线：**
- `src/` 目录为空，尚无任何仿真业务代码。
- 唯一测试目标 `tests/dependency_smoke_test.cc` 仅验证 C++20 语法、nlohmann/json 解析、SQLite 内存库打开三项依赖冒烟。
- `CMakeLists.txt` 只在 `BUILD_TESTING` 下构建冒烟测试，没有核心库、CLI 或覆盖率目标。
- 工具链已就绪：MSYS2 UCRT64 GCC 15.2.0、CMake 4.2.3、Ninja、GTest 1.17、nlohmann-json 3.12、SQLite 3.52、clang-format/clang-tidy 21.1.8。预设 `ucrt64-debug` / `ucrt64-tidy` 可用。

**已有设计依据（非代码）：**
- [02A 框架设计](../../doc/tech_reports/02A-框架设计.md)：给出组件划分 `scene / engine / models / sensors / faults / events / storage / cli`、步进顺序、确定性约束、事件信封、JSONL + SQLite 索引方案。
- [02A 任务书](../../doc/briefs/md/02A-数字孪生仿真内核-任务书.md)：8 项研究内容 + 8 项技术指标（单步 ≤2ms/P99≤5ms、4x 10 分钟无积压内存 ≤50MB、3 次重放逐条一致、≥12 类非法场景拦截、百万事件查询 ≤200ms、≥60 项单测覆盖率 ≥75%、自编 ≥5000 行、3 份交付文档）。
- [A02 总体实施计划](../../doc/tech_reports/A02-总体实施计划.md)：跨模块契约、里程碑、联调与验收。
- 项目规则：临时资料统一放 `.temp/` 且已 `.gitignore`。

**关键缺口：**
1. 没有可执行的仿真内核实现；
2. 场景 JSON Schema 与语义校验器未实现（Blaze v1.0.0 在 UCRT64 GCC 下编译失败，尚未接入，不能用 nlohmann 解析代替校验）；
3. 与 02B/03C 的接口契约尚未冻结（`run_id`、`seq`、命令生效步、快照/续传等），内核内部实现可先行，但公共字段须在冻结后对齐；
4. 没有确定性重放、性能、覆盖率的取证脚本。

本计划覆盖 02A 内核的代码实现，不重写已有的总体计划和任务书排期。

## 模块与文件

源码按 `src/<module>/` 组织，编译为核心静态库 `simcore_core`、CLI 可执行文件 `simcore_cli`、测试目标。公共头放 `src/<module>/public/` 或直接 `src/<module>/`，内部实现 `.cc`。

| 模块 | 职责 | 关键文件（建议） |
| --- | --- | --- |
| `common` | 基础类型、错误结构、JSON Pointer 路径、稳定排序工具 | `types.h`、`error.h`、`sort.h` |
| `rng` | 种子化 PCG、稳定子流、固定高斯变换（不依赖 `std::normal_distribution` 实现） | `pcg.h`、`random_stream.h` |
| `scene` | 场景 JSON 解析、Schema 校验、语义校验，输出不可变 `Scene` 与稳定 ID 表 | `scene.h`、`schema_validator.*`、`semantic_validator.*`、`loader.*` |
| `events` | 事件信封、类型枚举、序列号生成、JSON 序列化（借鉴 RFC 8785 稳定键序） | `event.h`、`event_serializer.*` |
| `engine` | 固定步长内核、时钟、命令入口、步进阶段编排（命令→故障→设备/环境→机器人→传感器→提交事件）、快照 | `engine.h`、`clock.*`、`snapshot.*` |
| `models` | 设备温度模型、机器人运动学、电量、里程计漂移、状态机 | `device_model.*`、`robot_model.*`、`state_machine.*` |
| `sensors` | 多速率采样（设备温度 1Hz、环境 0.5Hz、机器人 1Hz、里程计每步），噪声不回写真值 | `sensor.*`、`sensor_scheduler.*` |
| `faults` | 过热、漂移放大、通信中断（15 步离线）、驱动故障四类；命令式注入与清除 | `fault_manager.*` |
| `storage` | JSONL 追加写者、SQLite 可重建索引 `(run_id,type,sim_time_ms,seq)` 与续传键、查询/导出/分页、水位推进 | `jsonl_writer.*`、`index_store.*`、`query.*` |
| `cli` | 离线固定步数复跑入口；从 stdin/文件读场景与命令，stdout 写 JSONL，诊断走 stderr；外层倍速/暂停/单步调度 | `main.cc`、`runner.*` |
| `tests` | 各模块单元测试 + 确定性重放对照 + 性能夹具 | 按模块分 `*_test.cc` |

`CMakeLists.txt` 增加 `simcore_core` 库与 `simcore_cli`，链接 `nlohmann_json`、`SQLite::SQLite3`、`Threads`；Debug 预设开启 `--coverage`（可选，独立预设 `ucrt64-coverage`，避免影响常规构建）。测试仍由 `BUILD_TESTING` 控制。

## 实现步骤（依赖序）

1. **基础与确定性底座**：`common` 类型/错误、`rng` 种子化 PCG 与固定高斯变换。先让 RNG 可指定种子、子流独立、同种子同序列，并写单测锁定序列。这是后续全部确定性的前提。
2. **事件模型**：`events` 定义信封（`schema_version`/`run_id`/`seq`/`tick`/`sim_time_ms`/`type`/`payload`）、`seq` 单调生成器、稳定 JSON 序列化（固定键序与数值格式化）。写往返序列化与键序稳定测试。
3. **场景加载与校验**：`scene` 用 nlohmann 解析；Schema 校验先实现**最小子集校验器**（必填、类型、枚举、范围、JSON Pointer 错误定位），不依赖联网 Schema，不阻塞于 Blaze；语义校验覆盖 ID 唯一性、引用、几何、重叠、越界等。补齐任务书要求的 ≥12 类负例夹具与期望错误。这是中期前的独立可交付物。
4. **内核循环与时钟**：`engine` 固定 `dt=200ms`、`tick` 从 0 起、首步 `tick=1`；实现阶段顺序与同类对象 ID 稳定排序；命令按 `(effective_tick, input_seq)` 处理；禁止读墙钟。先做空转步进产生 `tick_advanced` 事件，验证时钟单调。
5. **设备与机器人模型**：`models` 温度稳态线性模型 + 过热累加；机器人位姿/速度限制/电量/里程计漂移；状态机（空闲/规划中/移动中/作业中/充电中 + 故障/急停，异常可恢复且未清故障不得恢复）。每步产出状态变化事件。
6. **多速率传感器**：`sensors` 按 `tick` 整除规则触发采样，噪声来自稳定 RNG 子流且不回写真值；验证同一 tick 多传感器读数一致。
7. **故障注入**：`faults` 四类故障以命令进入循环，在事件流留痕；验证注入不破坏确定性（同命令序列重放一致）。
8. **存储与索引**：`storage` JSONL 单写者按 `seq` 追加；SQLite 索引保存原文偏移/长度，仅在档案记录可读后推进可查询水位；实现按 `[from_ms,to_ms)` + 类型查询、分页、导出、续传；索引可从 JSONL 重建。
9. **CLI/worker**：`cli` 离线复跑入口，读场景与固定命令序列，输出 JSONL；支持外层倍速/暂停/单步（只改调度不改物理结果）。这是与 02B/03C 联调的进程边界。
10. **性能与覆盖率取证**：加性能夹具（30 设备/1 机器人/4 类传感器测单步均值与 P99）、4x 10 分钟长测脚本、百万事件查询基准；覆盖率预设统计语句覆盖率；确定性重放 3 次逐条 diff。
11. **契约对齐与文档**：契约冻结后，把公共字段、事件名、命令语义对齐到最终版本；交付内核设计说明书、引擎接口契约、测试报告三份文档（在 `doc/tech_reports/` 下）。

> 步骤 1–8 构成最小可运行内核（场景→推进→事件流），对应中期检查演示；步骤 9–11 对应联调与验收。

## 依赖与注意事项

- **契约冻结**：02B/03C 的接口契约在开题窗口冻结。步骤 3–8 的内部实现不依赖冻结即可推进，但 `events` 的公共字段、`cli` 的命令格式须在冻结后对齐；若契约字段与本计划假设冲突，以冻结版本为准并更新计划。
- **Schema 校验器**：Blaze v1.0.0 暂不可用。先实现最小子集校验器满足 ≥12 类负例；若后续接入第三方校验器，须先通过 `prefixItems`/`unevaluatedProperties`/动态引用/本地跨资源引用离线用例，未知引用不得联网。
- **确定性**：固定 PCG 变体与种子映射、稳定计算顺序、固定量化/舍入；禁 `std::hash`、禁容器迭代顺序参与、禁 fast-math、GCC 热路径关浮点收缩。先保证同环境三次一致，跨平台不预承诺。
- **不进热路径的东西**：不把 Python 回调、HTTP、WebSocket、磁盘路径探测放进每步；落盘与索引在步边界批量处理。
- **代码量与覆盖率**：目标自编 ≥5000 行、≥60 项单测、语句覆盖率 ≥75%。各模块落地即配套测试，不要最后补测。
- **Git 卫生**：第三方源码、二进制、`.temp/`、`build/` 不入库；临时试编资料放 `.temp/`（已有规则）。

## 验证

- 每次改动后：`cmake --preset ucrt64-debug`、`cmake --build --preset ucrt64-debug`、`ctest --preset ucrt64-debug` 全部通过。
- 格式与静态检查：`clang-format --dry-run --Werror` 对全部 `src/`、`tests/`；`cmake --preset ucrt64-tidy && cmake --build --preset ucrt64-tidy` 无错。
- 模块级：每个模块有独立单测目标，覆盖正常 + 边界 + 负例。
- 确定性：固定场景 + 固定命令序列连续运行 3 次，对输出 JSONL 逐条 diff（时间戳、位置、读数、状态、告警），100% 一致。
- 性能：单步均值 ≤2ms、P99 ≤5ms；4x 10 分钟无积压、内存增长 ≤50MB；百万事件 `类型+时间区间` 查询 ≤200ms。记录环境、负载、测量口径。
- 覆盖率：`ucrt64-coverage` 预设运行全部测试，语句覆盖率 ≥75%。

## 风险与处理

- **契约未冻结或后期变更**：内部模块先行，公共层隔离；冻结后若字段冲突，仅改 `events`/`cli` 边界并回归确定性测试，不动模型内核。
- **浮点重放漂移**：禁用 fast-math 与浮点收缩，固定量化；同环境先达标，跨平台单独验证、不混入口径。
- **Schema 校验器能力不足**：最小子集先交付任务书负例；第三方校验器接入前必须过离线方言用例，否则不替换。
- **性能不达标**：分别测步进、序列化、落盘、索引各自耗时，定位瓶颈后优化；禁止以丢事件换达标。
- **5000 行 / 60 测 / 覆盖率压力**：按模块边实现边测，定期统计；若临近中期仍缺口，优先保场景校验与最小内核演示，性能与覆盖率在联调阶段补齐。
- **工具链/依赖不可用**：`.temp/` 保留离线复现材料；README 记录离线构建步骤，确保无网络可跑全部测试。
