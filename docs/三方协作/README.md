# 三方协作指南

[项目首页](../../README.md) · [公共契约](../../contracts/v1/README.md) · [联调计划](../integration/README.md)

## 初次同步公共基线

由一位负责集成的成员确认本地工作区干净后，将 main 已提交的公共骨架同步到 develop。以下命令适用于本地还没有 develop、远程已有该分支的情况。

```bash
git fetch origin
git switch --track origin/develop
git merge --ff-only origin/main
git push origin develop
```

已经有本地 develop 时，第二步改用 `git switch develop` 并先运行 `git pull --ff-only origin develop`。无法快进时保留双方提交，通过合并请求处理分歧。不要改写共享分支历史。

## 个人分支

已存在的个人分支用 `git switch 分支名` 切换。新分支建议使用“模块编号_个人缩写-功能”的形式。以下以 02B 为例，先确认 develop 已含公共基线，再替换示例里的 me。

```bash
git fetch origin
git switch --no-track -c 02B_me-rule-engine origin/develop
git push -u origin HEAD
```

每项功能保持独立的提交说明。用 `git status -sb` 核对当前分支和文件，用 `git diff --cached` 复核准备公开的修改。按模块保存独立测试，公共样例和依赖不重复计入个人贡献。

## 合并与协作

1. 模块内部改动由该模块维护者负责。发现其他模块问题，提供复现输入、运行标识、期望与实际结果，交对应负责人处理。
2. 公共契约变更先讨论影响，三人书面确认后同步更新。仓库内容公开，确认记录可用评审链接，个人信息单独保存。
3. 从个人分支向 develop 提交合并请求，包含测试命令、已通过和未验证范围。发生冲突时先看双方差异，协调后解决，再跑公共检查。
4. 每周联调一次，按首次偏差定位问题。通过联合验证后从 develop 提交到 main。只有可复现的实际成果才打阶段标签。

## 提交前检查

- [ ] 已确认当前分支和 Git 作者身份。
- [ ] 只暂存本次功能涉及的文件，无凭证、个人附件、构建物或真实运行记录。
- [ ] 已运行本模块测试和公共样例校验。
- [ ] 涉及接口时附变更记录与版本确认。
