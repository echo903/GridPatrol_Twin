# 联调入口

跨模块测试放在这里，各模块的单元测试放在自己的 tests/。目前从项目根目录运行 `python -B contracts/v1/verify.py` 即可验证公共样例。

| 检查 | 操作 | 期望 |
|---|---|---|
| 正常到点 | 读取 [demo-ok](../contracts/v1/examples/demo-ok.jsonl)，从已应用序号 7 续读 | 收到 8–13，到点 1、告警 0、拦截 0，任务仍为 ACTIVE。 |
| 环境拦截 | 读取 [demo-block](../contracts/v1/examples/demo-block.jsonl)，从已应用序号 5 续读 | 收到 6–9，到点 0、告警 1、拦截 1，任务为 BLOCKED。 |
| 因果追溯 | 从拦截样例的告警 9 逆向读取 cause_seqs | 直接关联 7、8，沿 7 找到计划 5 与观测 6。 |
| 运行隔离 | 分别加载两个样例中的同名任务 T01 | 两份运行的任务状态互不覆盖。 |

[输入命令](../contracts/v1/examples/commands.jsonl) · [预期结果](../contracts/v1/examples/expected.json) · [实机验证计划](../docs/integration/README.md)

后续接入真实模块时，请保留原始片段作为回归输入。真实引擎还要输出完整采样和每步判断，事件总数可以多于手写片段。


## 离线终止与补读

[终止片段](../contracts/v1/examples/termination.jsonl) 仅用于扩展测试。把它接在 demo-block 原始 9 条后，对照 [protocol.json](../contracts/v1/examples/protocol.json) 验证第 11 条进入终止、第 12 条才封存。模拟同时恢复 demo-ok，验证跨运行隔离、错误确认和无关告警前因。原始 9 条与 13 条用例保持不变。
