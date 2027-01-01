# Scoop 应用打包依赖与 scoop.project 设计

**状态**　本文记录从 `scoop-bundle 0.2.0` 开始的设计与验收目标。`scoop.project 0.1.0` 和 `scoop-bundle 0.3.0` 的实际使用方法见[项目库说明](../scoop.project/README.md)与[打包命令](../README.md)。清单采用 schema 1，锁文件采用 format 2。

首版通过 `--build-result` 接受已有构建结果，`--manifest-map` 可显式提供清单位置。`plan` 只读检查这些输入或预编译产物，输出文件、依赖来源和扫描到的加载关系。Apple 交付到 `embed.json`，Xcode 工程消费和真机分发验收需要宿主配合。Wasm 交付到 `.web` 与随包材料。纯产物伴随清单、通用资源查找 API 和外部项目迁移留作后续工作。

**阅读导航**

- 工具开发者可从 [scoop.project](#2-独立库-scoopproject)、[独立发布](#3-scoopproject-的仓库组织与独立发布)和[收集规则](#5-从生产依赖图生成打包计划)开始。
- 库维护者可直接查看[声明示例](#4-库如何声明运行时需求)、[资源与许可](#6-资源说明文档和许可证)、[桌面动态库](#7-桌面动态库与-scoop-video-迁移)和 [Linux 系统包](#8-linux-系统包条件与私有-elf)。
- 平台交付见 [Apple Framework](#9-apple-framework-与-ios-宿主)和 [Wasm GC 项目打包](#10-wasm-gc-项目打包)。交付顺序与验收见[实施计划](#11-兼容迁移和实施计划)。

## 1. 要解决的问题

应用作者应当只维护应用自己的打包配置。库作者最清楚运行时会打开哪些动态库、读取哪些文件、要求发行版提供哪些包。库随版本发布这些声明，`scoop bundle` 从应用实际使用的生产依赖图收集它们，生成各格式的最终安装内容和依赖字段。

以播放器为例，`video-demo` 引用 `scoop.ui.video` 和 `scoop.video.tracks`。两者可能需要同一份 FFmpeg。期望 macOS 安装包中每个 ABI 文件只出现一次，Linux 的 deb 保留库声明的系统包条件，iOS 使用 AVFoundation 时不会顺带打入桌面 FFmpeg。用户能查到每个文件或条件由哪个库引入。

| 组件 | 负责 | 交付给下游 |
| --- | --- | --- |
| `scoop pm` 和构建驱动 | 版本求解、来源选择、锁文件生成与更新、构建前准备和编译 | 已锁定的图、可用的输入和构建结果 |
| `scoop.project` | 读取清单和锁文件，识别工作区与项目，查询已锁定的依赖关系 | 独立、只读的项目与图模型 |
| `scoop bundle` | 解读 `tool.bundle`，合并生产依赖的运行时需求，检查二进制，生成计划并按平台打包 | 安装包、Framework 或完整的 `.web` 目录及随包材料 |
| 应用和宿主工具 | 选择发布格式、标识、签名、外部文件位置及宿主集成方式 | 可发布的应用或 Xcode 工程 |
| `../scoop-ui-wasm` 计划新增的 npm 工具 | 消费 Wasm 打包结果，完成 JavaScript 集成、npm 包组装与发布 | JavaScript 接口及发布到 npmjs 的包 |

构建前如何获取 FFmpeg、准备 SDK、选择链接参数和安装系统包由 PM、工具链或现有构建环境处理。Bundle 不新增下载、安装、探测版本或执行库自带安装脚本的步骤。现有项目模式仍可调用一次 `scoop build --result-json`，构建期间 PM 根据原有选项管理锁文件。打包收集发生在构建成功之后。

### 1.1 现状与改动范围

- [项目入口](../src/project.scoop)通过 `scoop pm members --json` 选择一个 `executable`，读取应用配置并调用构建。预编译模式接受 `--executable --target --config`，跳过项目发现和构建。
- [配置与目标定义](../src/config.scoop)已有 `files`、条件、deb 和 RPM 字段。[打包入口](../src/main.scoop)已支持 `app`、`deb`、`rpm`、`appimage`、`nsis`、`msi`。目标表中虽有 iOS 和 Wasm GC，现有宿主检查和输出格式仍限于桌面。
- [部署代码](../src/deploy.scoop)已有文件布局和目标冲突检查。Mach-O、ELF、PE 递归扫描能发现链接依赖，无法完整覆盖 `dlopen`、`LoadLibrary`、字体、许可证或 JS 动态加载的文件。现有构建记录中的 `native_outputs[].resources` 主要走 macOS 应用复制路径。
- 新设计保留应用级配置和二进制扫描，加入库声明、按来源归属的统一计划和新的输出后端。第一阶段优先让现有桌面格式消费依赖图。Android、HarmonyOS 等工具可复用项目库，本次没有新增相应安装包格式的计划。

## 2. 独立库 scoop.project

### 2.1 对外边界

发布坐标拟为 `scoop:scoop.project`，Scoop 包名 `scoop.project`。调用者可以只解析内存文本，也可以从文件系统打开工作区。库不依赖 Bundle、CLI、编译器或 PM 可执行文件，不运行子进程、不联网、不写文件。IDE、构建工具、移动端工程生成器和依赖报告工具均可直接使用。

区分三类输入，允许分别加载。

| 输入 | 可回答的问题 | 缺少时的行为 |
| --- | --- | --- |
| `Cone.toml` 和工作区成员清单 | 有哪些成员、声明了什么、字段从哪里继承 | 返回带文件和字段位置的清单错误 |
| `Cone.lock` | 指定入口、用途、目标实际选择的版本、来源、直接边和传递边 | 仍可浏览清单。请求锁定图时报告缺失的锁文件或记录 |
| 调用者提供的源码目录、清单路径和构建产物位置 | 如何读取某个已锁定节点的工具配置、资源和实际二进制 | 仍可查询完整锁定图。需要打包该节点时给出缺少的输入 |

`scoop.project` 保留原始版本条件、`when`、来源声明和覆盖信息，供调用者展示。它不实施 SemVer 求解、合并版本范围、应用覆盖、重算条件边或判断该升级到哪个版本。PM 已经把选择结果写进了对应的 resolution。

### 2.2 项目、工作区和清单

| 拟议类型 | 内容 |
| --- | --- |
| `ConeKey`、`ConeCoordinate` | 分别表示 `group:name` 和 `group:name:version`。同名不同组必须可区分 |
| `ConeManifest`、`DependencyDeclaration` | `[cone]` 元数据、`kind`、三类依赖声明、源码和目标条件，保留 `native`、`publish`、`tool.*` 等原始 TOML 子树与定义位置 |
| `WorkspaceManifest`、`Workspace` | 工作区根、显式成员、默认成员、共享字段与共享依赖、锁文件位置。普通单项目也提供相同查询接口 |
| `Project`、`Subproject` | 清单路径、项目目录、相对工作区的根路径、原始和继承后的清单、所属成员及已注册的示例和测试子项目 |
| `ConeKind` | `library`、`executable`、`dynamic-library`、`native-app`。是否可以打包由调用者按输出格式决定 |

发现与选择规则如下。

1. 从传入的 `Cone.toml`、目录或当前目录定位最近清单。向上确认所属工作区和显式成员关系。普通项目以自身为根，不递归扫描相邻目录来扩充成员。
2. 同时有 `[cone]` 和 `[workspace]` 时根项目自动成为 `.` 成员。只有 `[workspace]` 的虚拟根没有自己的坐标。显式 `default-members` 优先，未提供时有根项目的工作区默认选根项目，虚拟工作区默认选全部成员。从具体成员进入时默认选择该成员。显式 `-p group:name` 按坐标选择。库允许返回多项，单个应用打包要求唯一入口。
3. `[[examples]]` 与 `[[test-cones]]` 登记独立子项目，保留所属成员、选择名、目标条件和相对根路径。它们可以有各自的 production/test 记录，共用所属工作区的锁文件，不自动成为默认成员。直接从子项目进入时选择该子项目，查询父成员时按需加载子项目清单。越界、重复、归属歧义和非法嵌套按 PM 的成员规则报告。
4. 仅对显式 `{ workspace = true }` 的字段展开 `[workspace.cone]` 或 `[workspace.dependencies]`。覆盖 group、version、license、authors、repository、homepage、documentation 等 PM 允许继承的项。继承路径以定义清单所在目录为基准，同时记录引用处。工作区内同名项目不会自动替代 registry 依赖。
5. `manifest.tool("bundle")` 返回可选 TOML 子树。`config` 的选择、工具字段校验和相对路径含义留给工具自身处理。`scoop.project` 无需随打包格式变化而发版。

### 2.3 锁文件与依赖分析

`Lockfile` 读取 `format = 2` 的 `[[resolutions]]`。每条 `LockedResolution` 使用 `ResolutionKey(root, purpose, target)` 唯一定位，保存 `root-coordinate` 和节点表。以[本仓库锁文件](../Cone.lock)为例，`(".", "production", "aarch64-apple-darwin")` 选择根工具的一张生产图。

- `root` 是相对工作区的规范路径，例如 `.`、`scoop.project`、`scoop.ui.video/examples/demo`。调用者指定其他锁文件位置时，选择键仍以工作区为基准。锁内 `path`、`artifact` 的相对文件路径以实际锁文件所在目录为基准，允许合法的外部路径依赖。
- `purpose` 至少区分 `production` 与 `test`。`target` 精确匹配 triple。`profile` 属于构建记录和产物缓存，不属于 resolution 键。找不到匹配项时列出候选键，禁止回退到宿主、其他入口、测试图或依赖库自己的锁文件。
- `LockedNode` 保存坐标、类型、`LockedSource`、`dependencies`、`test-dependencies` 和按生成器名称索引的 `build-dependencies`。后者各有独立的宿主生产图，保留其根、目标和节点。节点身份由图作用域与坐标共同确定，嵌套图也有自己的作用域。
- `LockedSource` 保留 path 的路径、artifact 的产物引用、Git 的仓库、提交、子目录和 references、registry 的地址、归档名和 SHA-256 及可选原生归档信息、sysroot 的逻辑名称。来源身份与实际机器上的解包目录分开存储。
- 校验格式、重复键、根坐标与根节点、重复节点、悬空边、不可达节点和环。仅允许 test 图的根节点有非空测试边。结构无效或格式版本不受支持时返回错误，不交付残缺图。可比较入口清单、锁内根坐标及构建记录来发现错配，但无法仅凭坐标相等证明整个锁仍有效。锁的有效性和更新由 PM 负责。

拟议接口按使用场景分组，以下为 API 草案。

| 操作 | 接口与语义 |
| --- | --- |
| 内存解析 | `ConeManifest.parse(text, origin)`、`Lockfile.parse(text, origin)`。保留路径基准和诊断位置，无需磁盘或 PM |
| 打开工程 | `Workspace.open(path)`、`workspace.members`、`workspace.project(key)`、`workspace.readLockfile()`。允许显式传锁文件路径 |
| 选择图 | `lock.resolutions`、`lock.graph(project, target, purpose)`。通过项目相对路径查找并核对坐标 |
| 正反向查询 | `graph.find(coordinate)`、`contains`、`directDependencies`、`transitiveDependencies`、`dependents`、`transitiveDependents` |
| 解释与排序 | `shortestPath(from, to)` 返回含两端的最短链。`topologicalOrder()` 依赖在前，同级按完整坐标稳定排序 |
| 非生产依赖 | 显式选择测试边。`buildDependencies(node)` 单独列出生成器和子图，常规遍历不会跨图 |

每张图建立正向和反向邻接表。传递遍历按节点去重，默认不包含起点。最短链同长时按坐标稳定选一条，仍保留所有入边供进一步解释。生产打包只遍历根节点和普通 `dependencies`，含 PM 明示的 `scoop.core`。排除测试边、生成器子图、未选成员和其他目标的声明。

以 `aarch64-apple-darwin` 为例，基线的 [Bundle 锁文件](../Cone.lock)中根生产图有 8 个节点，`scoop.cli` 生成器另有 6 个节点。收集器只检查前 8 个。[scoop-video 锁文件](https://github.com/scoop-lang/scoop-video/blob/6b16bf5436a0da9a0f555542e6b59effd7d66de7/Cone.lock)有 63 条顶层记录，`scoop.ui.video/examples/demo` 的生产图和测试图分别有 22 和 23 个节点。打包该 demo 时只取这 22 个生产节点。这些数量用于验证样本中的图隔离，实际收集以锁文件为准。

### 2.4 从锁定节点定位声明和文件

锁文件足以做依赖分析。它通常不包含库的 `[tool.bundle]` 内容，也不承诺提供 registry、Git 或 sysroot 的本机源码目录。Bundle 需要一个按图及节点索引的只读位置表，表项包括可用的 `manifest_path`、包根、构建输出、原生文件和来源标识。调用者负责提供位置，`scoop.project` 只按给定路径读取清单。

| 节点 | 位置来源与校验 |
| --- | --- |
| 根、工作区成员、path | 读取实际清单，按它自己的工作区展开继承，核对坐标。依赖边仍取自应用的锁 |
| registry、Git、sysroot | 使用本次构建或工具链已经准备好的目录映射，核对锁定来源和坐标。读取真实清单和随包发布的配置，禁止猜测缓存目录 |
| artifact 或仅有 `.slib` | 由调用者提供相匹配的清单与资源目录，或后续支持的伴随清单。仅凭二进制无法确认有无工具声明 |

现有[构建结果 schema 2](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/compiler/scoop/src/cli/presentation.rs#L138-L183)中的 `dependencies[]` 可提供坐标、指纹和 `.slib` 位置，不能据此推断所有源码根或实际共享库文件。第一步在 Bundle 适配层核对现有构建记录能覆盖的字段。缺少位置时，可由调用者提供显式映射，或从匹配的 `scoop pm metadata --offline --json` 结果提取已准备好的路径。后者只用于定位和一致性校验，图仍来自 `Cone.lock`。不依赖诊断用的清单文本，也不将 PM 的 JSON 协议固化为项目库 API。

**必须区分“已读取清单且无声明”和“无法读取清单”。** 完整收集模式下，无法证明节点声明是否齐全时报告 `SourceUnavailable`，包含坐标、来源、目标、引入链和缺失的路径类型。禁止默默漏包或在线补取。若工具链能明确标记某类节点不携带打包声明，可据此跳过并在计划中留下依据。位置接口和纯产物场景是切换默认收集行为前的验证项。

## 3. scoop.project 的仓库组织与独立发布

### 3.1 同仓开发，独立消费

建议在本仓库新增一个成员。根 Cone 继续产出 `scoop-bundle`，保留现有默认构建和 `[tool.install]`。两个包有各自的清单、测试、版本、发布文件集和标签，共用工作区的 `Cone.lock`。不要求消费者检出本仓库。

```text
scoop-bundle/
├── Cone.toml                 根 executable 和 workspace
├── Cone.lock                 由 scoop pm 维护
├── src/                      Bundle 配置、收集器、格式后端
├── tests/
└── scoop.project/
    ├── Cone.toml             独立 library
    ├── README.md
    ├── LICENSE-APACHE
    ├── LICENSE-MIT
    ├── src/
    └── tests/                含脱离本仓库也可运行的清单和锁文件样本
```

根清单拟合入下列条目，实际修改时与现有 `[dependencies]` 合并。

```toml
[workspace]
members = ["scoop.project"]

[dependencies]
"scoop:scoop.project" = { path = "scoop.project", version = "0.1.0" }
```

成员清单草案如下。首版使用现有基础库，文本解析和文件系统访问分层。`scoop.test` 仅用于测试，避免引入 Bundle 或生成器的依赖。

```toml
schema = 1

[cone]
group = "scoop"
name = "scoop.project"
version = "0.1.0"
kind = "library"
description = "只读访问 Scoop 项目、工作区和锁定依赖图"
license = "MIT OR Apache-2.0"
authors = [{ name = "Scoop contributors", url = "https://github.com/scoop-lang" }]
repository = "https://github.com/scoop-lang/scoop-bundle"
homepage = "https://scoop-lang.org/"
readme = "README.md"
categories = ["tools"]
keywords = ["workspace", "manifest", "dependencies"]

[dependencies]
"scoop:scoop.std" = "0.2.0"
"scoop:scoop.toml" = "0.2.0"
"scoop:scoop.platform" = "0.2.0"

[test-dependencies]
"scoop:scoop.test" = "0.1.0"

[publish]
include = ["src", "tests", "README.md", "LICENSE-APACHE", "LICENSE-MIT"]
```

项目库 README 需列出支持的清单和锁文件格式、查询示例、错误语义及兼容范围。PM 的 `members` 协议号 19 是[当前 Bundle 入口](../src/project.scoop)的约束，不作为库版本号。PM 格式升级通过新样本、兼容读取和明确的版本错误处理。项目库可单独修复解析问题，Bundle 仅在需要新 API 或提高最低兼容版本时更新依赖。

### 3.2 候选包、CI 和正式发布

当前 [CI](../.github/workflows/ci.yml) 从根清单计算唯一标签，[Release](../.github/workflows/release.yml) 只监听 `scoop/scoop-bundle/v*`。改造时引入固定的包选择表。表中版本仅用于说明首发顺序，发布时取被选清单的实际版本。

| 允许的标签示例 | 要核对的清单 | PM 选择器 | 归档内容 |
| --- | --- | --- | --- |
| `scoop/scoop.project/v0.1.0` | `scoop.project/Cone.toml` | `-p scoop:scoop.project` | 库、测试样本、文档、许可证 |
| `scoop/scoop-bundle/v0.3.0` | `Cone.toml` | `-p scoop:scoop-bundle` | CLI 和现有发布文件，依赖公开的项目库 |

1. **工作区验证。** CI 显式覆盖两个成员的格式、检查、测试和构建，保留各宿主安装包集成测试。用 `scoop pm package -p scoop:scoop.project --check` 和对应的 Bundle 命令检查文件集。分别产出候选归档，解包检查相互隔离、元数据、许可证和测试样本。项目库归档不能依赖父目录的文件。
2. **验证独立消费。** 用 PM 生成本地候选 registry，在干净目录只声明 `"scoop:scoop.project" = "0.1.0"`，编译并运行一个读取工作区和锁定图的消费者。再验证 Bundle 归档中的本地 `path + version` 已转成可从 registry 获取的版本依赖，无绝对路径或工作区覆盖。首发前用候选索引联调两包，避免要求尚未公开的项目库已存在于公共索引或离线缓存。
3. **隔离发布。** 手动运行只生成和验证指定候选包。正式标签必须精确匹配允许列表、清单坐标和版本，拒绝未知名称、示例和错版。复用同提交通过的 main CI，否则运行完整验证。上传作业只接收这一个包的已校验归档和摘要，沿用本地模拟 S3 的发布、重试和冲突测试。
4. **先库后工具。** 首先发布 `scoop.project`，读取正式索引、版本元数据和归档，核对摘要。全新缓存、无本地覆盖的独立消费者通过后，才发布依赖它的 Bundle 版本，并验证 `scoop install scoop:scoop-bundle` 和真实项目打包。之后两包可以分别发版。
5. **失败处理。** 候选失败不上传，库验证失败阻止依赖它的 CLI 发版。对已发布版本不覆盖不同内容。按 registry 机制撤回有问题的版本，修复并递增相应包版本。重试相同候选时验证已存在的摘要。

## 4. 库如何声明运行时需求

### 4.1 配置入口与权限

沿用 `[tool.bundle]` 和独立文件 `[bundle]`，拟在 schema 1 下增加可选表。应用与依赖库分开校验，库无需填写 `identifier`、图标或安装包版本。以下规则以该 Cone 在本次打包中的角色为准。生成器提供的 Web 入口和 SDK 入口可以由宿主提供等价的输出配置，无需桌面安装包字段。

| 配置 | 应用入口 | 被依赖的库 |
| --- | --- | --- |
| `schema`、`config` | 沿用现有格式 | 同样支持。无 `tool.bundle` 表示没有声明 |
| `[[tool.bundle.requires]]` | 可补充自己的运行时需求 | 可声明自身的文件、动态库、Framework 和 Web 目录 |
| `linux.deb.depends`、`linux.rpm.requires` | 声明应用自己的条件 | 可声明本库的系统包条件，随生产依赖传递 |
| `[[tool.bundle.files]]` | 保留原有显式映射和目录布局 | 不允许借此写入任意应用路径，使用 `requires` |
| `[[tool.bundle.providers]]` | 指定已准备好的一组外部文件的位置 | 只能引用逻辑名 |
| 应用标识、版本、图标、输出格式、平台策略、工具路径、签名 | 仅由入口或命令行控制 | 不接受。校验失败时指出所属库和字段 |

应用配置按 `--config`、清单中的 `config`、内联配置的顺序选择一份。命令行覆盖只作用于根应用，各库独立查自己的清单。`config` 必须是 `[tool.bundle]` 下唯一字段，指向含 `[bundle]` 的文件。库的外置文件必须位于本库包根内。外置表去掉 `tool.` 前缀，包括 `[[bundle.requires]]` 和 `[bundle.linux.deb]`。不递归包含其他配置文件。最终选中的表要求 `schema = 1`，下文的局部片段省略已声明的表头。

### 4.2 文件声明

每个 `requires` 项描述一组具有相同条件和来源的文件。Linux 系统包条件使用第 8 节的现有专用字段。

| 字段 | 拟议规则 |
| --- | --- |
| `kind` | 必填。`library` 表示私有共享库，`framework` 表示已有的 Apple Framework，`resource` 表示运行时资源，`document` 和 `license` 表示随包材料，`web` 表示已生成的完整 `.web` 目录 |
| `from` 或 `files` | 二选一。`from` 指一个文件或目录，`files` 是非空的明确路径列表，等价于多条同条件的 `from`。首版不展开 glob 或 shell 表达式 |
| `to` | 可选，仅用于单个 `from`。默认取源文件或目录末段，目录保留内部结构。目标相对各类型的安装目录。共享库必须保持加载器可解析的名称，Framework 和 Web 目录保持内部布局 |
| `provider` | 可选。指定已准备目录的逻辑名。省略时路径相对声明所在文件，即 `Cone.toml` 或外置配置的目录 |
| `when` | 沿用 `os`、`arch`、`env`，每项接收字符串或字符串数组。字段之间取交集，数组内任选，缺省不限制 |
| `formats` | 拟议的可选输出格式列表，例如只为 `appimage` 携带私有 ELF。缺省匹配该目标的全部适用格式 |

条件取自**构建目标**。例如 macOS 是 `os = "darwin"`，iOS 模拟器是 `os = "ios"` 和 `env = "simulator"`，Wasm GC 是 `arch = "wasm32"` 和 `env = "wasmgc"`。先检查结构、字段和条件值，再按目标和格式筛选，最后访问命中项的源文件。未选择 Windows 时不要求存在 Windows DLL。

`provider` 解决“同一种外部依赖在不同机器上放在哪里”。名称在一次应用打包内共享。应用只需要为目标绑定一次，各库可选用其中不同文件。根配置显式绑定优先于调用者提供的默认映射，同级同名同时命中多个不同根时报歧义。找不到绑定、文件或 ABI 不匹配时报告具体请求。禁止依据名字搜索网络、执行命令或猜测 Homebrew 前缀。

以下是应用外置 `Bundle.toml` 的局部示例。目录内容由现有环境提供。

```toml
[[bundle.providers]]
name = "ffmpeg"
path = "vendor/macos/ffmpeg"
when = { os = "darwin" }

[[bundle.providers]]
name = "ffmpeg"
path = "vendor/windows/ffmpeg"
when = { os = "windows" }
```

### 4.3 库配置示例

`scoop.ui.video` 的桌面 FFmpeg 需求可写在库本身。以下 ABI 名称与示例构建配套，升级 ABI 时由库维护者同步更新。`notices` 是示例约定的已备好许可材料目录。

```toml
[tool.bundle]
schema = 1

[[tool.bundle.requires]]
kind = "library"
provider = "ffmpeg"
when = { os = "darwin" }
files = [
    "lib/libavformat.63.dylib", "lib/libavcodec.63.dylib",
    "lib/libavutil.61.dylib", "lib/libswresample.7.dylib",
    "lib/libswscale.10.dylib",
]

[[tool.bundle.requires]]
kind = "library"
provider = "ffmpeg"
when = { os = "windows" }
files = [
    "bin/avformat-63.dll", "bin/avcodec-63.dll", "bin/avutil-61.dll",
    "bin/swresample-7.dll", "bin/swscale-10.dll",
]

[[tool.bundle.requires]]
kind = "license"
provider = "ffmpeg"
from = "notices"
to = "ffmpeg"
when = { os = ["darwin", "windows"] }
```

资源型库可独立声明字体、图标目录、说明文档和许可证。打包图标资源不会改变应用图标。

```toml
[tool.bundle]
schema = 1

[[tool.bundle.requires]]
kind = "resource"
from = "assets/Regular.ttf"
to = "fonts/Regular.ttf"
when = { os = ["darwin", "ios", "windows", "linux"] }

[[tool.bundle.requires]]
kind = "resource"
from = "assets/icons"

[[tool.bundle.requires]]
kind = "document"
from = "docs/usage.md"

[[tool.bundle.requires]]
kind = "license"
from = "assets/OFL.txt"
```

库发布到 registry 时必须把外置配置、库内资源、说明文档和授权材料纳入 `[publish]` 的实际归档。`[[publish.files]]` 可以调整归档位置，不能假定 PM 会重写任意 `tool.*` 中的路径。发布检查应解包后重新读取声明并验证路径。外部 provider 只发布声明，文档列出目录结构、ABI 及许可材料要求。

## 5. 从生产依赖图生成打包计划

### 5.1 输入模式

| 模式 | 收集范围 |
| --- | --- |
| 项目模式 | 从 `scoop.project` 选择入口，保留原有构建参数。一次构建成功后重读实际锁文件，核对构建记录中的根坐标、类型、目标、profile 和输出。多个格式复用同一构建和生产图 |
| 已有构建结果 | 外部工具已经完成构建时，直接交付根项目、匹配的锁、构建记录和位置表。Bundle 不重复编译 |
| 现有预编译模式 | 只有 `--executable --target --config` 时保留手工映射、显式声明和二进制扫描。计划注明缺少项目图，不能承诺传递声明齐全。后续可显式提供与产物匹配的图和输入清单 |

拟增加 `scoop bundle plan --json` 作为诊断入口，消费已有构建结果，输出与实际打包共用的计划。只读预览不安装、签名、修改产物或更新锁。缺少必要输入时指出需要哪份构建结果。具体传入构建记录和位置表的参数在接口验证后确定。现有打包命令的 `--message-format json` 继续输出原有成功或错误记录。

### 5.2 收集顺序

1. **定图。** 取 `(root, production, target)`，检查根与构建结果一致。应用自身先处理，再按完整坐标稳定排序处理可达依赖。菱形依赖只读一次，保留所有引入边。每个节点内部按声明顺序处理。
2. **取声明。** 读取入口配置和库的 `tool.bundle`。记录声明坐标、定义文件和字段位置。应用 `files`、命中条件的 `requires`、来自构建的资源与共享文件、系统包条件统一进入候选集合。`[native.libraries]` 只说明链接意图，不能推出文件位置、发行版包名或再分发许可。
3. **按格式展开。** 绑定 provider，展开列表和目录，规范路径并按相对路径排序。保留原始名称、解析后的文件、目标路径和操作类型。对构建记录中的 `native_outputs` 尽量保留原始生产者，无法确认时标注构建来源。已由构建器放入 `.web` 的文件以成品目录为准。
4. **递归扫描。** 以入口和所有显式私有二进制为起点，沿平台依赖表查找新文件，直到没有新增项。运行时手动加载的文件必须成为显式起点。系统组件按后端策略排除。记录每条加载关系及排除理由，必需私有库缺失时报错。
5. **合并并预检。** 校验架构、平台、ABI 名称、最低系统版本、目录占用和受保护路径。对每个格式分别归并系统条件、文件和生成项。输出重定位、包装、资源索引、签名等待执行动作及来源解释。
6. **落盘并验证。** 按计划在临时目录复制、修正、签名和生成元数据，检查最终引用与清单，再发布该格式的完整输出。某一格式的失败不得删除上次成功结果。

计划中的每项至少记录目标格式、来源坐标集合、声明位置、从根到声明者的引入链和最终去向。自动扫描追加“由哪个二进制引用”。调试输出可带本机路径，随产物分发的清单只保留可移植的相对路径与来源标识。

### 5.3 去重、冲突与安全

| 情况 | 处理 |
| --- | --- |
| 多个库声明同一真实文件，目标路径和复制、包装、签名语义相同 | 合成一项并追加所有来源。自动发现与显式声明也按此规则合并 |
| 同一文件需要出现在两个不同合法位置 | 分别保留。对共享库额外验证加载器最终会选到预期文件 |
| 不同来源竞争同一路径、同名 DLL、相同 install name 或 SONAME 指向不兼容文件 | 失败，显示两个来源、ABI、最终路径和各自引入链。不能由遍历顺序决定赢家 |
| 文件占用目录、目录覆盖文件、碰撞生成的主程序、plist、资源索引或安装器元数据 | 失败。目录可合并不冲突的子项，禁止覆盖保留项 |
| 库声明越界、绝对源路径、符号链接逃逸或循环 | 失败。所有源须留在声明包根或已授权 provider 根，目标须留在类型对应的安装根。应用原有可信 `files.from` 和 provider 根可指向外部构建目录 |

按目标平台检查大小写等价、Windows 保留名和非法字符。先规范化相对路径，再对真实文件和符号链接逐层检查。动态库 ABI 别名可以将真实文件复制到请求的 ABI 名下。Framework 内部合法相对链接按结构保留，禁止把开发机绝对链接带入成品。库声明不允许自定义可执行钩子、工具路径、签名身份、任意应用根目标或外部下载地址。

### 5.4 缓存和错误恢复

沿用[每格式缓存](../src/cache.scoop)、输出锁、临时目录、`--force` 和失败保留旧结果的机制。现有文件状态快照只覆盖部分变化，新增计划指纹至少包含以下输入。

- 计划格式版本、入口、目标、profile、输出格式、选中图的来源与边、相关库配置和应用有效配置。其他成员或其他目标的锁记录变化无需单独触发重打包。
- 所有命中项的源文件、目录成员增删、符号链接目标、provider 绑定、二进制扫描结果与搜索候选，包含此前缺失的候选。对资源、共享库、声明及随包清单使用内容摘要，避免同大小同时间戳替换造成误命中。
- 最终的 deb/RPM 条件、后端工具、重定位和签名参数。签名凭据不写入计划、日志或发布清单。

命中缓存前确认产物仍完整。源文件在计划与复制之间发生变化时中止并要求重新生成计划。错误至少包含阶段、目标、格式、来源和修复方向，例如“`video-demo → scoop.ui.video` 在 `darwin/app` 需要 `ffmpeg/lib/libavcodec.63.dylib`，已绑定的目录内缺少该文件”。

## 6. 资源、说明文档和许可证

保留应用 `files` 的现有 `to` 语义。来自库的 `resource` 默认相对 `<资源根>/cones/<group>/<name>/`，`document` 和 `license` 分别相对 `<资源根>/documents/<group>/<name>/` 与 `<资源根>/licenses/<group>/<name>/`。默认目录使用稳定坐标，不随补丁版本改变。确切版本、原始文件和归属写入计划。

| 输出 | 资源根 | 私有动态代码位置 |
| --- | --- | --- |
| macOS `app` | `Contents/Resources` | `Contents/Frameworks` |
| Linux `deb`、`rpm`、`appimage` | `usr/share/<identifier>` | `usr/lib/<identifier>/lib`，AppImage 在 AppDir 内采用相同相对布局 |
| Windows `nsis`、`msi` | 安装根下的 `resources` | 安装根或实际加载模块要求的目录 |
| iOS 宿主应用 | 由 Xcode 复制到应用资源目录，保留各库相对路径 | `<App>.app/Frameworks` 中并列的 Framework |
| Wasm GC `web` | 每个 `.web` 目录按加载器协议平铺运行时资源，文档与许可放在输出根下的 `documents/` 和 `licenses/` | `app.wasm`、`native.wasm` 和配套加载模块保留在入口目录 |

例如 `org.example:theme` 的 `to = "fonts/Regular.ttf"` 在 macOS 上落到 `Contents/Resources/cones/org.example/theme/fonts/Regular.ttf`。库应从应用资源根按自身坐标查找，不能依赖进程工作目录。后续可由运行库提供按坐标查找资源的公共 API，首版先固定路径契约。iOS 如需注册字体，由宿主根据计划生成或校验 `UIAppFonts`，库不能直接合并任意 plist。

保留应用现有 `native_outputs[].resources` 的可见路径。能确认归属的库资源按新规则进入计划，旧路径迁移须验证运行时读取逻辑。打包文档和许可不会使它们成为程序启动时必须打开的资源。库自身的 SPDX 标识不能代替字体、FFmpeg、编解码器等实际随包文件的授权材料。计划应能从每个再分发文件追溯其来源和携带的 notices，供发布者复核。

## 7. 桌面动态库与 scoop-video 迁移

### 7.1 macOS

[播放器当前配置](https://github.com/scoop-lang/scoop-video/blob/6b16bf5436a0da9a0f555542e6b59effd7d66de7/scoop.ui.video/examples/demo/Bundle.toml)和[打包脚本](https://github.com/scoop-lang/scoop-video/blob/6b16bf5436a0da9a0f555542e6b59effd7d66de7/scripts/bundle-macos.sh)由应用逐项列出五个 FFmpeg 动态库、准备真实文件并复制许可。运行时通过 `dlopen` 查找 `@executable_path/../Frameworks/` 下的 ABI 文件，主程序导入表没有完整记录这些需求。

1. 把第 4.3 节的声明放到 `scoop.ui.video`。`scoop.video.tracks` 独立声明自己使用的 format、codec、util 子集。应用仅绑定同一个 provider，五项与三项合并成五个直接入口。
2. 对 `libavformat.63.dylib` 等 ABI 链接，解析其文件内容并保留加载器请求的名称。复用 [Mach-O 扫描](../src/macos/macho.scoop)递归收集非系统依赖。系统 Framework 和系统动态库由系统提供，弱引用按平台策略处理。
3. macOS 允许在 `Contents/Frameworks` 内放置独立 `.dylib`。已有 `.framework` 作为整体复制，保留 `Versions/A`、`Versions/Current` 和资源等结构。在副本中修正 install name、加载路径和 rpath，清除开发机目录。按[应用签名流程](../src/macos/app.scoop)由内到外签名并验证。
4. 报告整个闭包的最高最低系统版本要求及引入链。显式部署目标低于某个依赖要求时失败，不能静默提高用户声明的支持下限。没有显式下限时在计划中列出推导值。

前期检查的一个旧版 demo 样本中，五个直接库又带入十一个私有库。主程序声明 macOS 15.0，部分间接库要求 27.2。这组数字只说明应检查传递依赖，不能作为固定文件表或发布基线。发布者还需按实际 FFmpeg 配置、附带的编解码器和再分发方式核对许可材料。[FFmpeg 许可说明](https://ffmpeg.org/legal.html)

### 7.2 Windows

`nsis` 和 `msi` 共用文件计划。在 [PE 扫描](../src/windows/pe.scoop)之前加入显式 DLL，递归检查其私有导入和目标架构。按大小写不敏感的 DLL 名检查来源，排除系统 DLL 和 API set。VC runtime 仍由应用选择 `system` 或 `app-local`。链接期的 `.lib` 或导入库不随运行时 DLL 自动打包。

[现有 Windows 脚本](https://github.com/scoop-lang/scoop-video/blob/6b16bf5436a0da9a0f555542e6b59effd7d66de7/scripts/build-windows.ps1)走预编译入口。迁移时改用项目模式，或交付这次构建匹配的图和清单映射。只有裸 `.exe` 的流程继续显式提供 DLL 和 notices。验收时在没有开发目录和 FFmpeg `PATH` 的环境安装、播放并卸载，分别验证两种安装器。

### 7.3 可选后端

上述声明适用于承诺提供 FFmpeg 软件解码的桌面版本。iOS 上的 AVFoundation、CoreMedia 等系统框架不进入 FFmpeg 文件计划。生产图只能说明某个 Cone 是否被选中，不能说明用户会不会调用某个函数。若同一目标要区分纯系统解码和软件解码，首选将可选后端拆成独立 Cone，使依赖图反映选择。首版不根据符号扫描猜测业务功能，也不设计新的特性求解器。

## 8. Linux 系统包条件与私有 ELF

### 8.1 两套原生字段

**库和应用都直接写目标包管理器的原始条件。** 每个字符串是一条完整条件。deb 和 RPM 各自维护，不引入通用的系统包描述语言或另一套 `kind = "system"`。以下为说明语法的库清单片段。deb 示例取自播放器的 Ubuntu 构建环境，RPM 示例只演示能力与布尔条件，具体提供者由目标发行版验证。

```toml
[tool.bundle]
schema = 1

[tool.bundle.linux.deb]
depends = [
    "libavformat62", "libavcodec62", "libavutil60",
    "libswscale9", "libswresample6",
]

[tool.bundle.linux.rpm]
requires = [
    "libavformat.so.62()(64bit)",
    "libavcodec.so.62()(64bit)",
    "libavutil.so.60()(64bit)",
    "libswscale.so.9()(64bit)",
    "libswresample.so.6()(64bit)",
]
```

音频库、GUI 库和应用可分别声明自己的条件。下面是另一份库配置，可与播放器的声明共同出现。

```toml
[tool.bundle]
schema = 1

[tool.bundle.linux.deb]
depends = ["libgtk-4-1 (>= 4.18)", "libpulse0 | libasound2t64"]

[tool.bundle.linux.rpm]
requires = ["gtk4 >= 4.18", "(pulseaudio-libs or alsa-lib)"]
```

### 8.2 确定性归并和输出

1. 生成 deb 只读 `linux.deb.depends`，生成 RPM 只读 `linux.rpm.requires`。应用在前，各库按第 5 节的顺序追加。缺字段等同于空数组。没有 RPM 声明时不把 deb 包名搬过去。
2. 去除每项首尾空白。原始输入含换行、NUL 或其他控制字符，或去空白后为空，均拒绝。内部空格、大小写、括号、选项、版本运算符和架构限定原样保留。禁止拆分逗号、空格、`|` 或布尔表达式。
3. 仅按去除首尾空白后的完整字符串精确去重。保留第一次出现的位置和所有贡献者。不同版本范围全部保留，不做版本比较、取交集、语义冲突判定、包名换算或应用覆盖。维护者需要改变条件时修改相应声明。
4. deb 将最终列表用 `, ` 连接成一条 `Depends:`，空列表省略该字段。RPM 为每项输出一行 `Requires:`。调整[现有 RPM 写入逻辑](../src/linux/packages.scoop)，移除仅接受一个或三个词的限制，保留 `rpmText` 对 `%` 的转义和 `AutoReqProv: no`。原始条件作为数据处理，不开放 spec 宏、脚本或额外控制字段。
5. Bundle 检查输入形状、输出安全和可追溯性。语法兼容性及可安装性由打包工具和目标发行版的测试环境验证。首版不识别发行版代号，不在运行机器上查询哪个包提供某个 SONAME。

**合并示例**　假设只考虑以下三个来源，应用先声明最低 GTK 版本，两个库部分重合。

| 来源 | deb 字符串，按声明顺序 | RPM 字符串，按声明顺序 |
| --- | --- | --- |
| 应用 | `libgtk-4-1 (>= 4.12)`、`libavutil60` | `gtk4 >= 4.12` |
| `org.example:audio` | `libpulse0 \| libasound2t64`、`libavutil60` | `(pulseaudio-libs or alsa-lib)` |
| `org.example:ui` | `libgtk-4-1 (>= 4.18)` | `gtk4 >= 4.18`、`(pulseaudio-libs or alsa-lib)` |

归并后，deb 的控制文件保留四项条件，RPM 的 spec 保留三行依赖。

```text
Depends: libgtk-4-1 (>= 4.12), libavutil60, libpulse0 | libasound2t64, libgtk-4-1 (>= 4.18)
```

```text
Requires: gtk4 >= 4.12
Requires: (pulseaudio-libs or alsa-lib)
Requires: gtk4 >= 4.18
```

计划中 `libavutil60` 同时指向应用和音频库。两个 GTK 版本条件均保留。RPM 布尔条件整体只出现一次，保留两个库的来源。最终以 `dpkg-deb -f <包> Depends`、`rpm -qp --requires <包>` 及隔离环境安装测试核对实际结果，允许原生工具对显示格式做规范化。

### 8.3 与 ELF 和 AppImage 的关系

[ELF 收集器](../src/linux/elf.scoop)继续递归处理 `DT_NEEDED`、SONAME、搜索路径和私有库重定位。deb/RPM 的系统目录依赖按现有规则留给系统，应用自带的私有库随包复制。原始系统条件不参与 ELF 文件选择，也不能证明某个共享库已随包携带。若声明者同时选择随包携带和系统安装，两项均会生效。

AppImage 不写入 deb/RPM 字段。按现有 AppImage 策略收集实际 ELF 闭包，沿用应用的 `linux.appimage.system-libraries` 排除项。只有动态加载才会用到的私有库可限制到这一种格式。

```toml
[[tool.bundle.requires]]
kind = "library"
provider = "ffmpeg"
from = "lib/libavformat.so.62"
when = { os = "linux", env = "gnu" }
formats = ["appimage"]
```

### 8.4 参考依据

`cargo-bundle` 的 [deb 后端](https://github.com/burtonageo/cargo-bundle/blob/787d710686480cea32960bcd4d9f762c2f9bbd53/src/bundle/linux/deb_bundle.rs#L128-L131)同样连接字符串写入依赖字段。该版本的[配置读取](https://github.com/burtonageo/cargo-bundle/blob/787d710686480cea32960bcd4d9f762c2f9bbd53/src/bundle/settings.rs#L439-L453)面向选中的包，[RPM 后端](https://github.com/burtonageo/cargo-bundle/blob/787d710686480cea32960bcd4d9f762c2f9bbd53/src/bundle/linux/rpm_bundle.rs#L4-L6)尚未实现。本设计借用直接写入原生条件的做法，并定义 Scoop 的传递收集规则。条件语义见 [Debian 软件包关系规范](https://www.debian.org/doc/debian-policy/ch-relationships.html)和 [RPM 布尔依赖](https://rpm.org/docs/latest/manual/boolean_dependencies.html)。

## 9. Apple Framework 与 iOS 宿主

### 9.1 输入和目标

`dyld` 是动态加载器，待包装的文件是 `.dylib`。macOS 的第三方动态库可独立随包。iOS 应用内分发的第三方动态代码应以 Framework 形式嵌入，Xcode 管理的 Swift 运行库按工具链规则处理。**macOS 二进制不能通过改名或添加目录变成 iOS 二进制。** 必须使用为正确平台和架构构建的产物。[Apple 包内容布局](https://developer.apple.com/documentation/bundleresources/placing-content-in-a-bundle)、[TN2435](https://developer.apple.com/library/archive/technotes/tn2435/_index.html)

| 场景 | 入口与产物 | Bundle 拟议职责 |
| --- | --- | --- |
| 现有 macOS 应用 | `executable` 和私有动态库 | 继续生成 `app`，支持现成 Framework 和裸动态库 |
| iOS 应用宿主 | `native-app` 主产物、构建暴露的共享文件和递归私有依赖 | 生成主 Framework、依赖 Framework 和宿主嵌入清单，交给 `scoop-ios` 与 Xcode |
| SDK 分发 | `dynamic-library` 及头文件、模块描述、相关运行库 | `framework` 输出单平台变体，`xcframework` 组合已完成的多个变体，提供依赖清单 |

引入按输入种类、目标和输出格式检查的宿主能力表。桌面保持本机限制，iOS 打包在具备 Apple 工具的 macOS 上执行。`aarch64-apple-ios` 和 `aarch64-apple-ios-sim` 分别使用设备和模拟器产物。即使 CPU 都是 arm64，也必须区分 `LC_BUILD_VERSION` 平台、架构、SDK 和最低系统版本。现有 Mach-O 读取器限制 macOS 且主入口要求可执行文件，需要按角色接受正确平台的 `MH_DYLIB`，拒绝静态归档、链接桩和错误切片。

### 9.2 声明和包装流程

已有的动态 Framework 使用 `kind = "framework"`，裸动态库使用 `kind = "library"`。输出后端按目标决定是否包装。下例分别展示设备和模拟器可用的预构建目录。每个目标的 provider 单独指向其适配的文件。

```toml
[[tool.bundle.requires]]
kind = "framework"
provider = "media-sdk"
from = "PlayerKit.framework"
when = { os = "ios", env = "none" }

[[tool.bundle.requires]]
kind = "library"
provider = "media-sdk"
from = "libPlayerKit.dylib"
when = { os = "ios", env = "simulator" }
```

1. 以构建记录中的实际主产物、显式声明和已知共享文件为起点，递归检查私有加载关系。若实际产出 `libscoop_runtime.dylib`、`lib<name>.dylib` 或其他动态依赖，逐项纳入。每个共享运行库只放一份，系统库和 SDK 链接桩不复制。
2. 为每个文件建立原 install name 到目标 Framework 名称的映射。已有 Framework 保持合法名称，裸库默认去掉 `lib` 前缀和 `.dylib` 后缀。ABI 后缀、非法模块名或名字碰撞需要宿主显式提供映射，不能猜测合并。入口 `native-app` 保持 `ScoopApp.framework/ScoopApp` 约定。
3. 在临时副本上创建平铺的 `Name.framework/Name` 与 `Info.plist`，填写唯一标识、`CFBundleExecutable`、`FMWK`、版本、平台和最低系统版本。SDK 或宿主编译需要时携带 `Headers` 和 `Modules/module.modulemap`。已有 Framework 先校验结构和二进制，再决定是否需要重定位。
4. 重写每个私有镜像的 `LC_ID_DYLIB` 和所有引用方相应的加载命令为 `@rpath/Name.framework/Name`。宿主设置 `@executable_path/Frameworks` 的运行时搜索路径。运行时代码硬编码的 `dlopen` 字符串不在加载命令中，需库作者改用兼容的查找方式。重写后复查依赖闭包，禁止残留构建目录引用。
5. 在 `MyApp.app/Frameworks/` 下并列放置所有运行时 Framework，禁止相互嵌套。仅修改副本，去掉因修改失效的临时签名，交由宿主 Embed & Sign。验证嵌入和签名，再检查最终归档中没有裸第三方动态库、错误平台或重复运行库。

### 9.3 与 scoop-ios 和 Xcode 的接口

[现有 scoop-ios 组装逻辑](https://github.com/scoop-lang/scoop-ios/blob/8fe562ca19aa44734c00ba2561fe27f80139bd95/src/framework.scoop)已有 `ScoopApp.framework`、`scoop_app.h`、`AppApi.h`、module map、plist 和缓存处理。保留其应用桥接约定。通用的二进制校验、包装、重定位和依赖枚举逐步移到 Bundle。宿主工程仍控制 SDK、部署下限、产品标识、资源复制、链接和签名。

建议嵌入清单逐项给出产物路径、逻辑名称、目标、是否需直接链接、是否嵌入、签名方式及资源映射。工程生成器由固定的一个主 Framework 改为处理完整列表。宿主直接使用的接口进入 Link 阶段，全部运行时 Framework 进入 Embed & Sign 或等价的 `CodeSignOnCopy` 流程。验证模拟器启动、真机装载、Archive 和分发校验，包装成功本身不保证通过 App Store 审核。

SDK 的多个平台变体分别校验后，按逻辑库调用 `xcodebuild -create-xcframework`。设备和模拟器各保留独立切片，一个 SDK 有多个动态库时分别交付并列的 XCFramework 与依赖清单。宿主只嵌入所选变体中的 Framework。[Apple 多平台二进制 Framework 指南](https://developer.apple.com/documentation/xcode/creating-a-multiplatform-binary-framework-bundle)

## 10. Wasm GC 项目打包

**`scoop bundle` 的工作到交付完整的 `.web` 目录和随包材料为止。** JavaScript 集成、npm 包组装和发布到 npmjs 由 `../scoop-ui-wasm` 计划新增的 npm 工具负责。普通 Wasm 项目可直接使用 Bundle，打包阶段无需安装或调用这些工具。

### 10.1 输入与依赖图

按 `wasm32-unknown-wasmgc` 目标读取最终 `executable` 的生产图。项目模式可沿用构建驱动。外部工具已经构建入口时，按第 5.1 节交付该入口对应的项目、锁文件、构建记录和位置表，避免重复编译。

`../scoop-ui-wasm/docs/js-binding-release.md` 第 2 节和[现有生成器](https://github.com/scoop-lang/scoop-ui-wasm/blob/ccaa30d0b45d0379608d21c848d130032feebc5f/js-binding/packages/generator/project.mjs#L170-L193)说明了选图的原因。生成的服务入口在业务库之外还依赖 `scoop.js.runtime` 和 `scoop.json`，UI 入口还会引入 `scoop.ui` 与 `scoop.ui.wasm.bridge`。只读业务库的依赖图会漏掉这些运行时组件声明的文件。Bundle 按锁定图收集，无需硬编码这些库名。服务和 UI 分别构建时，每个入口独立打包。

### 10.2 输出与收集规则

拟议的 `web` 格式通过构建记录中的 `output_layout = "web-application"`、`output` 和 `entry` 识别混合 Wasm 产物。入口应为目录内的 `app.mjs`。单独的 `.wasm` 文件不符合这一格式。文件整理无需宿主系统名与目标的 `os = "none"` 相同。

以下是含一份字体的打包结果。两个 `.mjs` 文件是工具链已经生成的加载模块，按原样随包保留。

```text
widgets.web/
├── app.mjs
├── app.wasm
├── native.mjs
├── native.wasm
├── resources.json
└── Regular.ttf
```

库可以为当前入口补充资源，或引用一份已经打包完成的独立 `.web` 目录。主入口由构建记录确定，无需重复声明。

```toml
[[tool.bundle.requires]]
kind = "resource"
from = "fonts/Regular.ttf"
when = { arch = "wasm32", env = "wasmgc" }

[[tool.bundle.requires]]
kind = "web"
provider = "prebuilt-services"
from = "service.web"
when = { env = "wasmgc" }
```

1. 按[工具链产物布局](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/compiler/linker/src/materialize.rs)校验五个固定文件和 `resources.json` 的所有引用。在暂存目录中保留两对 `.mjs`、`.wasm` 文件的原始字节和相对路径。缺失文件、链接逃逸和目标冲突均报错。
2. 当前[加载器](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/runtime/wasm/app.mjs#L14-L20)按 `resources.json` 中的文件名数组读取资源。沿用 `--web-resource` 的平铺基名规则，目录按文件展开。拒绝多层目标路径、保留名、大小写冲突和同名不同内容的文件。
3. 保留索引原有顺序，按计划追加当前入口的新资源。对构建器已放入的同名同内容文件核对摘要后复用。只更新暂存副本的 `resources.json`，逐项验证索引中的名称能定位到随包文件。文档和许可证按第 6 节放在 `.web` 目录旁，不加入运行时索引。
4. `kind = "web"` 引用的成品目录单独校验、整体复制到输出根下，保留自己的 `resources.json`。若需收集该入口的传递声明，先用它自己的生产图完成打包。禁止将不同入口的资源索引合并。

### 10.3 交付边界

Bundle 返回打包结果的输出位置，调用者可以整体移动 `.web` 目录。打包验收只检查产物完整性、路径、资源索引和随包材料。

`../scoop-ui-wasm` 的 npm 工具负责生成 JavaScript 绑定、类型声明、`assets.json` 及 `package.json`，处理多入口组合、宿主加载和 npmjs 发布。这些工作及其集成测试归该仓库维护。Bundle 不读取 npm 发布配置，不生成 JavaScript 接口，也不运行 `npm pack` 或 `npm publish`。

## 11. 兼容、迁移和实施计划

### 11.1 兼容策略

- 旧应用继续使用 `[tool.bundle]`、独立 `Bundle.toml`、`--config` 和 `files`。根应用已写的 Linux 条件与库条件合并，旧声明不自动删除。依赖库从未声明打包需求时应保持原有安装路径和格式默认值。
- 新增库声明采用单独的字段白名单，避免用应用校验器要求库填写应用信息。老版 Bundle 不会收集新库声明，库文档需说明最低工具版本和旧版手工配置方法。新字段加入应用配置前先更新工具。
- 迁移期先提供只读计划，与现有包的文件、依赖和启动行为逐项比较。确认当前 registry、Git、sysroot 和纯产物节点的声明可得性，再切换项目模式的默认收集路径。完整模式不以无提示跳过缺失节点来维持兼容。
- 纯产物支持可参考 `<name>.native/native-outputs.json` 的伴随文件机制，后续定义可移植的打包声明和资源索引，绑定坐标、目标、产物指纹及文件摘要。旧 `.slib` 不假定内含 `tool.bundle`，首版不修改其格式或 `Cone.lock`。

### 11.2 分阶段交付

| 阶段 | 工作内容 | 进入下一阶段前的验证 |
| --- | --- | --- |
| 1. 项目库 | 增加独立成员，实现清单、工作区、子项目、锁定图和诊断。将 PM 协议适配留在调用层 | 与 PM 的成员选择和依赖图对照通过。无 PM、无网络、只读目录中可运行库测试 |
| 2. 独立发布 | 按第 3 节拆分候选归档、标签校验和 CI。先验证候选 registry，再独立发布项目库 | 新消费者能从公共 registry 使用该库。Bundle 候选包不含本地 path，旧 CLI 发布路径仍可用 |
| 3. 计划与 Linux | 接入构建结果和位置表，实现可解释计划、生产图收集、原始 deb/RPM 字段归并和诊断 | 以真实工作区和多层库验证顺序、去重、来源及最终包字段。确认各类节点无静默漏收 |
| 4. 桌面文件 | 接入 provider、资源、文档、许可、私有二进制、扫描、冲突和缓存，逐步迁移视频 demo | 三个桌面平台在干净环境启动，跨格式对照通过后移除应用重复声明及多余的暂存步骤 |
| 5. Wasm 打包 | 读取最终入口的生产图，整理 `.web`，合并 `resources.json`，复制文档和许可证 | 用服务与 UI 两类构建样本独立打包，整体移动输出后所有文件引用仍有效。无需 npm 工具 |
| 6. Apple | 拆分平台和宿主检查，支持 `native-app`、`dynamic-library`、单切片 Framework、宿主嵌入清单及 XCFramework | 模拟器、真机、Archive、签名与 SDK 消费者验证通过，现有 macOS 应用回归通过 |
| 后续 | 视纯产物覆盖情况引入伴随声明，评估统一资源查找 API 和更细的可选后端 | 保持旧产物可诊断，已发布的项目库和 Bundle 可以各自演进 |

项目库候选验证可与 Bundle 收集器联调并行。Web 和 Apple 后端共享计划协议，桌面发布无需等待移动端和 Web 全部完成。每个里程碑只对外声明已经通过对应验收的格式。

### 11.3 验收矩阵

| 范围 | 必测场景与预期 |
| --- | --- |
| 项目发现 | 单项目、带根工作区、虚拟工作区、成员子目录、默认选择、继承路径、独立嵌套工作区、注册的示例和测试子项目。与 `scoop pm members --json` 对照 |
| 锁定图 | 用本仓库与 `scoop-video` 的真实锁做样本，与相同入口、目标、用途的 `scoop pm deps --json` 比对节点和边。验证更换锁文件目录、同名不同组、菱形、宿主生成器隔离、测试边、环、悬空边、重复键和未知格式 |
| 输入完整性 | 无锁可读清单，无源码可查图，完整收集缺清单必须报错。构建结果与锁来源或目标不一致时拒绝。整个分析过程不改写锁文件 |
| 发布 | 分别解包两个候选，检查版本、元数据、独立文件集和消费者。手动运行不上传，错标签失败，相同摘要可重试，不同摘要不能覆盖 |
| 条件与资源 | 未命中目标的文件可缺失。验证同名字体、大小写冲突、非法路径、链接逃逸、应用文件冲突、外置配置相对路径、图标和文档归属 |
| Linux | 精确重复、同包不同版本、deb 备选、RPM capability 和布尔条件、百分号、空项与换行。解包检查字段并安装。AppImage 仅验证 ELF 和运行时文件 |
| macOS / Windows | 仅动态加载的入口、间接私有库缺失、ABI 别名、同名 DLL 冲突、最低版本、签名、无开发机搜索路径启动。NSIS 与 MSI 的有效载荷一致 |
| iOS | 拒绝 macOS 切片和设备、模拟器混用。验证主库和多级私有依赖并列嵌入、无失效加载路径、共享运行库唯一、真机与模拟器启动、归档及签名 |
| Wasm 打包 | 校验五个固定文件、资源索引、字体与许可归属、入口隔离、重名与缺失诊断。确认 `.mjs` 和 `.wasm` 字节不变，原构建目录未被修改 |
| 缓存和恢复 | 冷启动与复用、仅改库声明、同大小替换文件、增删目录项、切换 provider、只改其他目标、并发打包、签名或后端失败后保留旧产物 |

### 11.4 需要在实现前验证的接口

1. **位置表覆盖率。** 对照当前 `--result-json`、PM 的离线元数据及真实 sysroot，列出能定位清单、明确没有声明、只有产物三种情况。尤其要验证隐式 `scoop.core` 和共享运行库。若缺少稳定字段，优先补充只读的位置或伴随清单协议，避免绑定 PM 缓存内部结构。
2. **产物接口。** 与 `scoop-ios` 确认 Framework 名称映射、Xcode 链接和嵌入清单。用 Wasm 构建样本核对 `.web` 相对路径、资源索引和随包材料的布局。固定版本化样本后再冻结 CLI 形态。
3. **真实发行环境。** 由各库维护者在支持的发行版、SDK 和 ABI 组合中验证原生条件、运行时加载与授权材料。发布说明列明已验证的组合，不能把一个开发机样本推广到所有平台。

项目与发布规则以 [Scoop 包管理规范](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/docs/specs/SCOOP-PACKAGE-SPEC.md)和 [Registry v1 方案](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/docs/package-manager/REGISTRY-V1.md)为对照。共享产物的输入边界参见 [Scoop 动态库用法](https://github.com/scoop-lang/scoop/blob/e393e86a183580170607f49d96c18129c3493449/docs/dynamic-library/USAGE.md)。
