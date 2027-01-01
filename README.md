# scoop-bundle

用 Scoop 编写的应用打包工具。支持从项目生产依赖图收集库的运行时声明，也可以直接打包已有的二进制或 Web 目录。桌面安装包在对应的系统上生成。

| 系统 | 格式 | 支持的目标 |
| --- | --- | --- |
| macOS | `app`、`framework`、`xcframework` | arm64、x86_64 |
| iOS | `framework`、`xcframework` | macOS 上处理 arm64 设备和模拟器产物 |
| Wasm GC | `web` | `wasm32-unknown-wasmgc` 的混合应用 |
| Linux | `deb`、`rpm`、`appimage` | aarch64、x86_64，GNU 或 musl |
| Windows | `nsis`、`msi` | x86_64，MSVC 或 LLVM MinGW |

## 构建与安装

scoop-bundle 0.3.0 使用 Scoop 0.2.0-alpha.4 和 0.2.0 基础库。Windows 上把下文的 `scoop` 换成 `sco`。从 registry 安装后即可使用 `scoop bundle`。

```sh
scoop install scoop:scoop-bundle
scoop bundle --version
scoop bundle --help
```

本项目在 [Cone.toml](Cone.toml) 的 `[build-dependencies]` 中声明了 `scoop:scoop-cli-generator`。Scoop 自动为构建机编译并缓存 `scoop.cli` 生成器，无需全局安装。首次构建需要联网获取依赖。

在仓库根目录中可以用 `scoop install --path .` 安装当前源码，也可以直接运行构建出的程序。以 macOS 为例。

```sh
scoop build . --release -o ./target/scoop-bundle
./target/scoop-bundle examples/resources --format app --message-format json
```

[资源示例](examples/resources/Cone.toml) 可以在三个系统上运行。它从安装位置读取内容，启动时的工作目录可以任意选择。[窗口示例](examples/gui/Cone.toml) 还演示了 GUI subsystem、Windows manifest 和图形应用的运行依赖。

## 打包项目

在应用的 `Cone.toml` 中加入 `[tool.bundle]`。默认使用 Cone 的名称与版本，覆盖时可指定 `name`、`display-name` 和 `version`。

```toml
[tool.bundle]
schema = 1
identifier = "org.example.notes"
display-name = "Notes"
description = "A desktop notebook"
license = "MIT"
publisher = "Example"
icons = ["assets/icon.png"]

[[tool.bundle.files]]
from = "assets"
to = "assets"
kind = "resource"

[tool.bundle.macos]
formats = ["app"]

[tool.bundle.linux]
formats = ["deb", "rpm", "appimage"]
categories = ["Office"]

[tool.bundle.linux.deb]
maintainer = "Example <dev@example.org>"

[tool.bundle.windows]
formats = ["nsis", "msi"]
vc-runtime = "system"

[tool.bundle.windows.msi]
upgrade-code = "2c3f594f-7374-409f-b74b-b2b37e54db45"
```

为自己的应用选择唯一的 `identifier` 和 MSI `upgrade-code`，后续版本沿用相同的值。相对路径以配置文件所在目录为基准。也可单独写一个含 `[bundle]` 的 TOML 文件，用 `[tool.bundle]` 下唯一的 `config = "packaging.toml"` 引用，或用命令行 `--config` 指定。

```sh
scoop bundle path/to/Cone.toml -p org.example:notes --profile release
scoop bundle path/to/project --format deb --format rpm --output-dir dist
```

项目模式通过 [scoop.project](scoop.project/README.md) 选择一个入口，运行一次 `scoop build --result-json`，随后读取对应的生产锁定图。仅在需要时使用 `scoop pm metadata --offline` 定位已准备的源码清单。支持 `--target`、`--target-dir`、`--macos-deployment-target`、`--locked`、`--offline`、`--frozen` 和 `-j`。可以用 `--scoop`、`--package-manager` 和 `--sysroot` 指定工具链。子进程继承当前环境，编译进度实时写到 stderr。

## 打包已有文件

准备一份独立的 `packaging.toml`，明确指定名称、版本、目标和可执行文件。此模式跳过项目解析和编译。

```toml
[bundle]
schema = 1
identifier = "org.example.notes"
name = "notes"
version = "1.2.0"
description = "A desktop notebook"

[bundle.linux.deb]
maintainer = "Example <dev@example.org>"
```

```sh
scoop bundle --executable ./notes --config packaging.toml \
  --target x86_64-unknown-linux-gnu --format deb
```

## 资源与原生依赖

`files` 支持文件或目录。`to` 相对于所选 `kind` 的目录。`when.os`、`when.arch` 和 `when.env` 接受一个值或数组。例子见 [资源示例](examples/resources/src) 与 [窗口示例](examples/gui/src)。

| `kind` | macOS | Linux | Windows |
| --- | --- | --- | --- |
| `resource` | `Contents/Resources` | `usr/share/<identifier>` | `resources` |
| `executable` | `Contents/MacOS` | `usr/lib/<identifier>/bin` | 安装根目录 |
| `library` | `Contents/Frameworks` | `usr/lib/<identifier>/lib` | 安装根目录 |
| `framework` | `Contents/Frameworks` | 不适用 | 不适用 |
| `file` | 包根目录 | 包根目录 | 安装根目录 |

工具会读取 Mach-O、ELF 和 PE 依赖表并递归收集私有库。可以用 `library-search-paths` 补充搜索目录。运行时动态加载的插件和数据文件需要显式映射。临时副本用于重定位和签名，保留原始文件。

## 库声明和打包计划

应用与库均可在 `Cone.toml` 写 `[tool.bundle]`，或用 `config` 指向带 `[bundle]` 的文件。以下是一个库的声明。

```toml
[tool.bundle]
schema = 1

[[tool.bundle.requires]]
kind = "resource"
from = "assets"
when = { os = ["darwin", "linux", "windows"] }

[[tool.bundle.requires]]
kind = "license"
from = "LICENSE"

[[tool.bundle.requires]]
kind = "library"
provider = "ffmpeg"
files = ["lib/libavformat.63.dylib", "lib/libavcodec.63.dylib"]
when = { os = "darwin" }

[tool.bundle.linux.deb]
depends = ["libavformat62", "libpulse0 | libasound2t64"]

[tool.bundle.linux.rpm]
requires = ["libavformat.so.62()(64bit)", "(pulseaudio-libs or alsa-lib)"]
```

应用通过 `[[tool.bundle.providers]]` 绑定已准备好的目录，例如设置 `name = "ffmpeg"` 和 `path = "vendor/ffmpeg"`。库未指定 provider 时，`from` 和 `files` 相对声明文件。目录与链接不得越出包根或 provider 根。库发布时需将自带文件及外置配置纳入其源归档。`requires` 也支持 `document`、`framework` 和 `web`，可用 `formats = ["appimage"]` 等条件限制输出格式。`to` 仅用于单个 `from`。

按应用在前、库完整坐标排序的顺序收集。deb、RPM 的每个元素是一条原始条件，仅移除首尾空白并按全文去重，AppImage 忽略这两项。库的资源相对资源根放在 `cones/<group>/<name>/`，文档与许可证分别放在 `documents/<group>/<name>/` 和 `licenses/<group>/<name>/`。应用级 `files` 保持原路径。应用控制工具、签名和安装设置。

```sh
scoop build examples/resources --release --result-json > result.json
scoop bundle plan examples/resources --build-result result.json --json
scoop bundle examples/resources --build-result result.json
```

`plan` 不构建、不写包。`--build-result` 读取与当前项目和锁一致的构建记录。缺少源码的产物可用 `--manifest-map paths.toml` 提供 `[manifests]` 表，键为带版本的完整坐标，值为相对该文件的清单路径。工具链的 `scoop.core` 预编译产物无需映射。只有 `--executable` 时仅收集显式配置与可扫描的二进制依赖。

## Web 和 Apple SDK

- `--format web` 从最终的 Wasm GC 入口收集运行时文件，输出目录含完整的 `.web`、独立的许可和文档。已有目录可传 `--executable path/to/app.web --target wasm32-unknown-wasmgc --config Bundle.toml`。资源按基名加入 `resources.json`。JavaScript 绑定、npm 包和发布由 `scoop-ui-wasm` 的工具处理。
- `--format framework` 处理 `dynamic-library`、`native-app` 或预编译的 Apple 动态库。每个私有镜像生成独立 Framework，输出 `embed.json` 和资源。宿主按清单链接和嵌入，设置 `@executable_path/Frameworks` 并签名。`[tool.bundle.apple]` 支持 `name`、`headers`、`minimum-system-version`，`[tool.bundle.apple.names]` 将特殊文件名如 `"libcodec.2.dylib"` 映射到合法模块名。应用桥接头文件由宿主提供。
- `--format xcframework --slice path/to/other/package` 将当前变体与已生成的另一平台 Framework 目录组合，`--slice` 可重复。需要 Xcode。每个变体须有相同的库名和适用的目标切片。

完整规则、示例和后续计划见[依赖设计](docs/bundle-dependencies.md)。

## 平台工具

打包前请准备对应的程序。工具从 `PATH` 选择，也可在 `[tool.bundle.tools]` 或独立配置的 `[bundle.tools]` 中按名称指定实际路径。

- macOS 使用 `lipo`、`install_name_tool`、`codesign` 和 `plutil`。支持 ICNS 和正方形 PNG，PNG 转换使用 `sips` 与 `iconutil`。`macos.signing.mode` 默认为 `ad-hoc`，也可选 `identity` 或 `none`。证书模式要传 `identity`，可配 `entitlements`、`hardened-runtime` 和 `timestamp`。附加 plist 用 `macos.info-plist` 指定。
- Linux 使用 `patchelf`、`ldconfig` 和标准文件工具。deb 依赖 `dpkg-deb`，RPM 依赖 `rpmbuild`。AppImage 需要 `file`、`appimagetool`、正方形图标和匹配架构的 type-2 runtime。可以在 `PATH` 提供 `runtime-aarch64` 或 `runtime-x86_64`，也可指定 `tools.appimage-runtime`。打包时显式传递 runtime。图标缩放使用 ImageMagick 的 `magick` 或 `convert`。`linux.actions`、`linux.categories`、`linux.terminal` 控制桌面入口。
- Windows 需要 NSIS 的 `makensis.exe`，或 WiX 5 的 `wix.exe` 和同版本 `WixToolset.UI.wixext.dll`。可以用 `tools.wix-ui-extension` 指定扩展，WiX 的 `TEMP` 目录须可由系统 ANSI 代码页表示。支持 ICO，PNG 转换需要 ImageMagick 的 `magick.exe`。`windows.install-mode` 默认为 `per-user`，也可选 `per-machine`。应用使用 VC runtime 时显式选择 `system` 或 `app-local`，后者需提供可随应用分发的 DLL。通知注册要求开始菜单快捷方式。`windows.signing` 通过证书存储的 `certificate-thumbprint` 和 `timestamp-url` 调用 `signtool` 签名并验证。

带预发布标记或构建信息的版本需要为所选格式指定平台版本。macOS 使用 `short-version` 和 `build-version`，deb 和 RPM 各用 `version`，NSIS 用 `file-version`，MSI 用 `product-version`。

## 产物与验证

每种格式单独发布到 `<输出目录>/<目标>/<profile>/<identifier>/<格式>/`。默认输出目录为 `target/bundle`，已有程序的 profile 是 `prebuilt`。`--format` 可重复，未指定时使用对应平台的 `formats`，再默认选择 app、deb 或 nsis。

`--message-format json` 按行输出 `bundle` 或 `bundle-error` 记录。成功记录包含 `output` 和 `reused`。输入保持不变时复用上次结果，`--force` 强制重打包和签名。同一格式的任务按输出目录加锁，失败时保留之前的成功产物。

```sh
scoop fmt --check --workspace .
scoop check . --workspace --release
scoop check . --workspace --tests --release
scoop test . --workspace --release
scoop build . --workspace --release
python3 integration/test_bundle.py
scoop pm package -p scoop:scoop.project --check .
python3 integration/check_candidate.py
```

集成测试使用当前系统的打包工具，在临时目录解包和运行示例，并检查传递依赖、缓存、错误恢复与驱动输出。Linux 额外需要 `rpm2cpio` 和 `cpio`，可以设置 `SCOOP_BUNDLE_TEST_MAKENSIS` 指向 `makensis` 来编译 NSIS 测试脚本。Windows 使用 MSVC 开发者环境、7-Zip 和 Windows Installer。各平台的准备步骤见 [CI](.github/workflows/ci.yml)。

## 发布

CI 在四种宿主环境运行测试，并用 Scoop PM 生成 `registry-candidate`。候选包在本地模拟的 S3 存储中验证上传、重试和冲突处理。手动运行 Release 时，输入与 `Cone.toml` 一致的标签，例如 `scoop/scoop.project/v0.1.0`，只生成并验证候选包。

分别推送 `scoop/scoop.project/v<版本>` 或 `scoop/scoop-bundle/v<版本>` 标签时才会发布对应的单个归档。先发布项目库并验证公共 registry 能独立消费，再发布依赖它的工具。Release 复用相同提交在 `main` 上通过的 CI，否则先跑完整测试。仓库 Actions 需要配置变量 `R2_ENDPOINT_URL`、`R2_BUCKET_NAME` 和密钥 `R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`。

## 许可

可选择 [MIT](LICENSE-MIT) 或 [Apache-2.0](LICENSE-APACHE)。
