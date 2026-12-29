# GridPatrol_Twin

**变电站巡检数字孪生平台**

值班员下达巡检任务后，机器人能否开始作业？如果途中停下，能否还原当时的位置、环境和安全判断？本项目将仿真、任务规划与监控回放放在同一个仓库，用一份有序事件记录串起这两个问题。

[快速开始](#快速开始) · [模块分工](#模块分工) · [候选接口](contracts/v1/README.md) · [联调样例](integration/README.md) · [Git 协作](#git-协作) · [验证计划](docs/integration/README.md)

> **当前进度 · 公共骨架**
> 已提供模块目录、接口讨论稿、交换数据 Schema、两套仿真场景和可执行的样例检查。仿真引擎、规则引擎、Web 服务与前端仍待开发。接口待三方书面确认，当前不提供在线演示。仅用于教学仿真。

## 快速开始

首次运行只需 Git 和 Python 3.11。以下命令在项目根目录执行。公共样例无需数据库、模型密钥、Node.js 或其他同学的服务。

### 1. 获取仓库

```bash
git clone https://github.com/echo903/GridPatrol_Twin.git
cd GridPatrol_Twin
```

已经克隆的同学直接进入现有仓库，先用 `git status -sb` 确认当前分支。已有个人分支的同步方法见下文。

### 2. 安装依赖并运行

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r contracts/v1/requirements.txt
.\.venv\Scripts\python.exe -B contracts/v1/verify.py
```

**Linux / macOS**

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r contracts/v1/requirements.txt
./.venv/bin/python -B contracts/v1/verify.py
```

安装依赖后可以离线重复校验。若出现 `ModuleNotFoundError: jsonschema`，检查安装依赖和运行脚本是否使用了同一个 Python 解释器。

**可选的容器方式**

```bash
docker compose run --rm --build contracts
```

第一次构建需要拉取镜像和依赖。当前 [Compose](compose.yaml) 只包含一次性校验服务，运行结束后退出。完整平台后续再接入 web、api、db。

### 3. 判断是否跑通

校验全部通过时进程退出码为 0，输出如下。

```text
PASS S01: 20 devices, 10 points
PASS S30: 30 devices, 10 points
PASS demo-ok: 13 events, {'arrivals': 1, 'alarms': 0, 'blocks': 0}
PASS demo-block: 9 events, {'arrivals': 0, 'alarms': 1, 'blocks': 1}
PASS 12 negative protocol cases
PASS v0.4: protocol objects, alert evidence and two-run recovery fixtures
```

[v0.4 草案](contracts/v1/README.md) 新增四份接口附件、[进程交接示例](contracts/v1/examples/protocol.json)与离线终止补读测试。

这些结果来自手写样例。它们检查结构、部分跨事件约束和预期统计。实际仿真、安全不变量、并发和性能需要在模块实现后单独测试。

## 模块分工

| 模块 | 主要职责 | 第一次提交建议 |
|---|---|---|
| [02A · 仿真内核](02A/README.md) | 校验场景、固定步长仿真、传感器与故障、事件存档及查询 | 加载 S01，生成初始状态，推进一步并写出事件。 |
| [02B · 规划与安全校验](02B/README.md) | 自然语言分解、规则库、A* 路径、执行前与执行中校验 | 先写湿度边界测试，再输出可追溯的拦截裁决。 |
| [03C · 监控与回放](03C/README.md) | REST 与 WebSocket、二维地图、告警、回放、报告、权限与部署 | 从样例绘制机器人和任务状态，恢复断线后的告警详情。 |

```mermaid
flowchart LR
    U["值班员"] <-->|任务与反馈| C["03C 监控与回放"]
    C <-->|计划与预览| B["02B 规划与安全校验"]
    C -->|确认与控制| A["02A 仿真内核"]
    A <-->|观测与裁决| B
    A -->|统一赋号、追加存档| E["规范事件流"]
    E -->|实时补读与历史查询| C
```

02A 管理仿真真值和原始档案，02B 对裁决负责，03C 对操作授权、展示与回放负责。三方通过公开接口交接，避免直接依赖其他模块的内部数据表。完整设计见[架构与数据归属](docs/architecture/README.md)。

## 读懂第一条告警

以“对 1 号主变做一次红外测温”为例。两个运行都使用 [S01 场景](contracts/v1/examples/scene.json)，各自的湿度初值、续传起点和预期统计见 [expected.json](contracts/v1/examples/expected.json)。

| 运行 | 环境湿度 | 样例内的最后状态 | 用途 |
|---|---:|---|---|
| [demo-ok](contracts/v1/examples/demo-ok.jsonl) | 60% | 机器人到达 P01，开始作业 | 验证位姿更新与到点统计。片段在测温完成前结束。 |
| [demo-block](contracts/v1/examples/demo-block.jsonl) | 85% | 已确认的计划被拦截 | 验证规则证据、告警和断线续传。 |

打开第二个文件，每行是一条事件。第 5 条记录值班员确认，第 6 条记录湿度 85%，第 7 条给出超过 80% 门槛的拦截裁决，第 8 条将任务标为 BLOCKED，第 9 条产生告警。浏览器已经处理到 5 时，只需补读 6 至 9。

- 用 `(run_id, seq)` 识别事件。不同运行可以有相同的序号。
- 用 `tick` 表示仿真步，`sim_time_ms = tick × 200`。同一时刻的事件按 `seq` 排序。
- 用 `cause_seqs` 回查证据。点击告警 9 应先找到 7 和 8，再从 7 找到 5 和 6。
- 对比[输入命令](contracts/v1/examples/commands.jsonl)与结果，区分命令已接收、人工已确认、规则已放行。

## 仓库结构

```text
GridPatrol_Twin/
├── 02A/                 仿真内核
│   ├── core/            场景、物理和采样
│   ├── runner/          调度与执行
│   ├── archive/         事件存档与查询
│   ├── scenes/          模块场景
│   └── tests/           内核测试
├── 02B/                 任务规划与安全校验
│   ├── planning/        任务和路径规划
│   ├── safety/          规则解释和执行校验
│   ├── rules/           规则文件与规则 Schema
│   ├── providers/       模型适配与 Mock
│   └── tests/           安全不变量和单元测试
├── 03C/                 监控与回放
│   ├── web/             浏览器前端
│   ├── api/             后端与实时推送
│   ├── deploy/          部署配置
│   └── tests/           接口与会话测试
├── contracts/v1/        候选接口、Schema、样例和校验器
├── docs/                架构、接口索引、联调计划和协作流程
├── integration/         跨模块联调用例
├── .github/             合并请求模板
├── .env.example         本地配置示例，暂不需要填写
└── compose.yaml         公共校验服务
```

目录中的 `.gitkeep` 用于让 Git 跟踪空目录。首次加入实际文件时可移除对应占位文件。02A、02B、03C 是责任目录，后续 Python 包在各目录下使用合法的包名。

## Git 协作

| 分支 | 用途 |
|---|---|
| `main` | 可复现的公共基线与通过联调的阶段版本。 |
| `develop` | 三方集成。初次搭建后先从 main 同步公共骨架。 |
| 个人分支 | 在自己的责任目录开发，通过 Pull Request 合入 develop。示例为 `02A_sjy-sim-core` 和 `03C_xyx-monitor-replay`。 |

**首次同步**　公共骨架先进入 main。若个人分支创建得更早，可以在自己的分支中执行以下命令。操作前请提交或妥善保存本地改动。

```bash
git status -sb
git fetch origin
git switch 03C_xyx-monitor-replay
git merge --ff-only origin/main
```

把示例分支换成自己的实际分支。若提示不能快进，说明分支已分叉，请检查双方提交再合并。不要强制覆盖同学的历史。

**日常提交**　develop 同步基线后，先合入它的最新变化。下面以 03C 的一次告警功能提交为例。

```bash
git fetch origin
git merge origin/develop
git add 03C/
git diff --cached
git commit -m "feat(03C): 增加告警等级筛选"
git push -u origin HEAD
```

推送后在 GitHub 发起个人分支到 `develop` 的合并请求，按[模板](.github/pull_request_template.md)说明改动、测试结果及跨模块影响。联调通过后再将 develop 合入 main。以上为团队协作约定，不代表仓库已启用分支保护。

- 用本人 Git 身份提交。提交说明写清模块、行为和关联测试，避免多人的工作集中由一人提交。
- 公共接口变化需三位负责人确认同一版本。同步更新[契约](contracts/v1/README.md)、Schema、正反例及[变更记录](contracts/v1/CHANGELOG.md)。
- 仓库公开。密钥、数据库、原始运行档案、个人报告和签字材料保存在本地。提交前检查暂存差异。
- 更多分支操作、分工和冲突处理见[三方协作指南](docs/三方协作/README.md)。

## 技术路线与后续验收

计划采用 Python 3.11、pytest、FastAPI、PostgreSQL、Vue 3、TypeScript、Canvas 2D 与 ECharts。原始事件采用 JSONL，查询索引采用 SQLite。完整平台计划使用 Docker Compose 部署。

先用手写片段对齐字段和状态，再接真实仿真与裁决，最后测故障恢复、五端一致性、时间轴定位与报告统计。详见[联调入口](integration/README.md)和[验证计划](docs/integration/README.md)。
