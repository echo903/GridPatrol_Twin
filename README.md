# 02A_SimCore

变电站巡检数字孪生仿真内核。当前代码只验证 C++20 工具链和依赖，尚未实现仿真业务。

## Windows：MSYS2 UCRT64

采用 [MSYS2 UCRT64](https://www.msys2.org/docs/environments/) 的 GCC，进入 **UCRT64** 终端后运行以下命令。不要和 MINGW64/MSVCRT、CLANG64 或 `/usr/bin` 的编译工具混用。若需刷新滚动仓库，先按 [MSYS2 完整升级流程](https://www.msys2.org/docs/updating/)处理；不要执行仅刷新数据库的部分升级。已有兼容包时 `--needed` 会跳过。

```bash
pacman -S --needed mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,gtest,nlohmann-json,sqlite3,clang,clang-tools-extra}
```

| 用途 | MSYS2 UCRT64 包（省略 `mingw-w64-ucrt-x86_64-`） | 本机验收包版本 | CMake / 命令入口 |
| --- | --- | --- | --- |
| C++20 编译与覆盖率工具 | `gcc` | `15.2.0-13` | `g++`、`gcov` |
| 可选调试器 | `gdb` | `17.1-3` | `gdb` |
| 构建配置与测试驱动 | `cmake`（项目要求 ≥3.25） | `4.2.3-1` | `cmake`、`ctest` |
| 构建预设生成器 | `ninja` | `1.13.2-1` | `ninja` |
| 单元测试 | `gtest` | `1.17.0-1` | `GTest::gtest_main` |
| JSON 解析（不做 Schema 校验） | `nlohmann-json` | `3.12.0-1` | `nlohmann_json::nlohmann_json` |
| SQLite 索引基础 | `sqlite3` | `3.52.0-1` | `SQLite::SQLite3` |
| 格式化、静态分析（不更换编译器） | `clang`、`clang-tools-extra` | 两者均为 `21.1.8-4` | `clang-format`、`clang-tidy` |

上表是本机复现基线，不是各依赖的最低版本约束。SQLite 在测试程序运行时需要同一工具链的 DLL；GoogleTest 只用于测试。尚未配置内核覆盖率统计，`gcov` 可用不表示达到任务书覆盖率。

## 配置、构建和验证

在仓库根目录运行。依赖由本机包管理器提供，CMake 不下载依赖。

```bash
cmake --preset ucrt64-debug
cmake --build --preset ucrt64-debug
ctest --preset ucrt64-debug
clang-format --dry-run --Werror tests/dependency_smoke_test.cc
cmake --preset ucrt64-tidy
cmake --build --preset ucrt64-tidy
```

预设生成 `compile_commands.json`，测试预设在没有发现测试时失败。`BUILD_TESTING=OFF` 会关闭冒烟测试及其依赖发现；默认请保持开启。Windows 上运行测试时，应保留 UCRT64 的 `bin` 在 `PATH` 中以加载同一工具链的 DLL。

## 离线复现

联网准备机使用同一 UCRT64 仓库快照和目标机的基础包集合。保存 `pacman -Q` 版本清单，并收集全部目标包及传递依赖的签名包归档；不要假定当前机器的 `/var/cache/pacman/pkg` 包含早已安装的依赖。将所需归档用于本地签名仓库，或在离线机用 `pacman -U` 对完整包集合安装，保留签名验证，不混用不同时点的 ABI 包。从干净构建目录执行上述配置、构建和测试即可核验离线流程。

## Google C++ Style

遵循 [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html)。源文件使用 `.cc`，头文件使用 `.h`；类型用 `PascalCase`，普通变量用 `snake_case`，类数据成员使用尾随下划线，常量如 `kStepMs`。头文件自包含并使用路径导出的 include guard；包含顺序为对应头、C 系统头、C++ 标准库、第三方头、项目头。`.clang-format` 以 Google 为基线，`.clang-tidy` 启用选定的 Google 风格与分析检查；工具通过不代替人工审查。

## Draft 2020-12 校验

JSON 解析冒烟测试不表示 JSON Schema 校验通过。原生候选 [Sourcemeta Blaze v1.0.0](https://github.com/sourcemeta/blaze/tree/refs/tags/v1.0.0)（提交 `208d0d4`，源码归档包含 Core）已独立尝试构建：UCRT64 GCC 15.2.0 配置通过，但 Core JSON Pointer 的数组索引构造在 Win64 GCC 下因 `unsigned long` 参数与索引类型不匹配而编译失败，未安装、未启用、未运行方言测试。不以 Draft 7 实现代替，也不隐式安装 Python 运行依赖。后续接入须先验证 `prefixItems`、`unevaluatedProperties`、动态引用和本地跨资源引用，且未知引用不得触发联网。
