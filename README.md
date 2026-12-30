# scoop-bundle

用 Scoop 编写的桌面应用打包工具。它可以从可执行 Cone 构建应用，也可以直接打包已有的可执行文件。每种格式都在对应的桌面系统上生成。

| 系统 | 格式 | 支持的目标 |
| --- | --- | --- |
| macOS | `app` | arm64、x86_64 |
| Linux | `deb`、`rpm`、`appimage` | aarch64、x86_64，GNU 或 musl |
| Windows | `nsis`、`msi` | x86_64，MSVC 或 LLVM MinGW |

## 构建与安装

scoop-bundle 0.2.0 使用 Scoop 0.2.0-alpha.1 和 0.2.0 基础库。Windows 上把下文的 `scoop` 换成 `sco`。从 registry 安装后即可使用 `scoop bundle`。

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

项目模式通过 `scoop pm members` 选择一个可执行 Cone，只运行一次 `scoop build --result-json`。支持 `--target`、`--target-dir`、`--macos-deployment-target`、`--locked`、`--offline`、`--frozen` 和 `-j`。可以用 `--scoop`、`--package-manager` 和 `--sysroot` 指定工具链。子进程继承当前环境，编译进度实时写到 stderr。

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
scoop fmt --check .
scoop check . --release
scoop check . --tests --release
scoop test . --release
scoop build . --release
python3 integration/test_bundle.py
scoop pm package --check .
```

集成测试使用当前系统的打包工具，在临时目录解包和运行示例，并检查传递依赖、缓存、错误恢复与驱动输出。Linux 额外需要 `rpm2cpio` 和 `cpio`，可以设置 `SCOOP_BUNDLE_TEST_MAKENSIS` 指向 `makensis` 来编译 NSIS 测试脚本。Windows 使用 MSVC 开发者环境、7-Zip 和 Windows Installer。各平台的准备步骤见 [CI](.github/workflows/ci.yml)。

## 发布

CI 在四种宿主环境运行测试，并用 Scoop PM 生成 `registry-candidate`。候选包在本地模拟的 S3 存储中验证上传、重试和冲突处理。手动运行 Release 时，输入与 `Cone.toml` 一致的标签，例如 `scoop/scoop-bundle/v0.2.0`，只生成并验证候选包。

推送 `scoop/scoop-bundle/v<版本>` 标签才会向 registry 发布。Release 复用相同提交在 `main` 上通过的 CI，否则先跑完整测试。仓库 Actions 需要配置变量 `R2_ENDPOINT_URL`、`R2_BUCKET_NAME` 和密钥 `R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`。

## 许可

可选择 [MIT](LICENSE-MIT) 或 [Apache-2.0](LICENSE-APACHE)。
