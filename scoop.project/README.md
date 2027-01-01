# scoop.project

只读解析 schema 1 的 `Cone.toml` 和 format 2 的 `Cone.lock`。不运行 PM、不联网、不写文件。先由 `scoop pm` 或正常构建生成对应入口和目标的锁定记录。

```toml
[dependencies]
"scoop:scoop.project" = "0.1.0"
```

```scoop
import scoop.project.*

fun main() {
    val ws = Workspace.open()
    val project = ws.selected[0L]
    val graph = ws.readLockfile().graph(project, "aarch64-apple-darwin")
    for (id in graph.transitiveDependencies(graph.root)) println(id)
}
```

`Workspace.open(path)` 从成员或注册子项目向上查找工作区。`members` 列出所有普通成员，`selected` 按当前位置和默认成员选择，`project("group:name")` 显式选择。`manifest.cone` 已展开共享字段，`raw` 保留原始表，`tool(name)` 返回工具子表。`dependencies` 中的 `definition` 标记相对来源路径的定义清单。

可直接对内存文本调用 `ConeManifest.parse(text, origin, workspace)` 和 `Lockfile.parse(text, origin)`。缺少锁不影响打开清单。图按根路径、用途和目标精确匹配，`find` 按完整坐标查找。正反向查询、最短路径和依赖优先排序默认沿生产边，查询测试图时显式传 `tests = true` 可包含测试边。生成器用 `buildDependencies(id)` 单独访问。图中的 `source.data` 保留锁文件提供的来源信息，`source.path` 仅对本地路径与产物可用。

非法结构、缺失记录和图错误抛出 `ProjectError`。文件访问和字段类型错误由平台库与 TOML 库报告。版本求解、来源准备和过期检测由 PM 负责。

可按 MIT 或 Apache-2.0 许可使用。
