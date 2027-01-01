"""Exercise the public CLI with real packaging tools on its host platform."""

import json
import os
import platform
import plistlib
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OS = platform.system()
ARCH = {"arm64": "aarch64", "amd64": "x86_64"}.get(
    platform.machine().lower(), platform.machine().lower()
)
TARGET = {
    "Darwin": f"{ARCH}-apple-darwin",
    "Linux": f"{ARCH}-unknown-linux-gnu",
    "Windows": "x86_64-pc-windows-msvc-ucrt",
}[OS]
BIN = (
    ROOT
    / "target"
    / TARGET
    / "release"
    / "scoop"
    / "scoop-bundle"
    / ("scoop-bundle.exe" if OS == "Windows" else "scoop-bundle")
)


def run(*args, cwd=None, **kwargs):
    result = subprocess.run(args, cwd=cwd, check=False, capture_output=True, **kwargs)
    if result.returncode:
        raise AssertionError(
            f"{args}\n{result.stdout.decode(errors='replace')}\n{result.stderr.decode(errors='replace')}"
        )
    return result.stdout


class BundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.output = self.root / "out"

    def cli(self, *args, success=True):
        result = subprocess.run(
            [BIN, *args, "--output-dir", self.output, "--message-format", "json"],
            cwd=self.root,
            check=False,
            capture_output=True,
        )
        self.assertEqual(
            result.returncode == 0,
            success,
            (result.stderr + result.stdout).decode(errors="replace"),
        )
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertTrue(rows)
        self.assertTrue(all(row["schema"] == 1 for row in rows))
        if success:
            for row in rows:
                self.assertEqual(row["kind"], "bundle")
                self.assertTrue(Path(row["output"]).exists())
        return rows

    def test_web(self):
        web = self.root / "app.web"
        web.mkdir()
        for filename in [
            "app.mjs",
            "app.wasm",
            "native.mjs",
            "native.wasm",
            "existing.ttf",
        ]:
            (web / filename).write_bytes(filename.encode())
        (web / "resources.json").write_text('["existing.ttf"]')
        (self.root / "extra.ttf").write_bytes(b"extra")
        cfg = self.root / "web.toml"
        cfg.write_text(
            "[bundle]\nschema=1\nidentifier='org.example.web'\nname='web'\nversion='1.0.0'\n"
            "[[bundle.requires]]\nkind='resource'\nfrom='extra.ttf'\nwhen.env='wasmgc'\n"
        )
        args = [
            "--executable",
            web,
            "--config",
            cfg,
            "--target",
            "wasm32-unknown-wasmgc",
        ]
        plan = json.loads(run(BIN, "plan", *args, "--json", cwd=self.root))
        self.assertEqual(plan["kind"], "bundle-plan")
        self.assertFalse(self.output.exists())
        dest = Path(self.cli(*args)[0]["output"]) / "app.web"
        self.assertEqual(
            json.loads((dest / "resources.json").read_text()),
            ["existing.ttf", "extra.ttf"],
        )
        self.assertEqual((web / "resources.json").read_text(), '["existing.ttf"]')
        self.assertEqual(
            (web / "native.wasm").read_bytes(), (dest / "native.wasm").read_bytes()
        )
        self.assertTrue(self.cli(*args)[0]["reused"])
        cfg.write_text(cfg.read_text() + "to='existing.ttf'\n")
        self.cli(*args, success=False)
        (web / "native.wasm").unlink()
        self.cli(*args, success=False)
        self.assertTrue((dest / "native.wasm").is_file())

    @unittest.skipUnless(OS == "Darwin", "requires Xcode")
    def test_frameworks(self):
        cfg = self.root / "sdk.toml"
        cfg.write_text(
            "[bundle]\nschema=1\nidentifier='org.example.sdk'\nname='Main'\nversion='1.0.0'\n"
        )
        (self.root / "dep.c").write_text("int dep(void) {return 42;}\n")
        (self.root / "main.c").write_text(
            "extern int dep(void); int api(void) {return dep();}\n"
        )
        for sdk, suffix, target in [
            ("iphonesimulator", "-simulator", "aarch64-apple-ios-sim"),
            ("iphoneos", "", "aarch64-apple-ios"),
        ]:
            work = self.root / sdk
            work.mkdir()
            cc = [
                "xcrun",
                "--sdk",
                sdk,
                "clang",
                "-dynamiclib",
                "-target",
                f"arm64-apple-ios16.0{suffix}",
                "-Wl,-headerpad_max_install_names",
            ]
            dep = work / "libDep.dylib"
            binary = work / "libMain.dylib"
            run(
                *cc,
                self.root / "dep.c",
                "-o",
                dep,
                "-install_name",
                "@rpath/libDep.dylib",
            )
            run(
                *cc,
                self.root / "main.c",
                dep,
                "-o",
                binary,
                "-install_name",
                "@rpath/libMain.dylib",
            )
            before = binary.read_bytes()
            flags = ["--executable", binary, "--config", cfg, "--target", target]
            out = Path(self.cli(*flags, "--format", "framework")[0]["output"])
            self.assertEqual(binary.read_bytes(), before)
            self.assertTrue((out / "Dep.framework/Dep").is_file())
            self.assertIn(
                b"@rpath/Dep.framework/Dep",
                run("otool", "-L", out / "Main.framework/Main"),
            )
            self.assertEqual(
                len(json.loads((out / "embed.json").read_text())["frameworks"]), 2
            )
            if suffix:
                sim = out
        self.cli(
            *flags[:-1], "aarch64-apple-ios-sim", "--format", "framework", success=False
        )
        xc = Path(
            self.cli(*flags, "--format", "xcframework", "--slice", sim)[0]["output"]
        )
        for name in ["Dep", "Main"]:
            info = plistlib.loads((xc / f"{name}.xcframework/Info.plist").read_bytes())
            self.assertEqual(len(info["AvailableLibraries"]), 2)

    def test_version_matches_cone(self):
        with (ROOT / "Cone.toml").open("rb") as manifest:
            cone = tomllib.load(manifest)["cone"]
        expected = f"{cone['name']} {cone['version']}"
        for option in ("--version", "-V"):
            self.assertEqual(run(BIN, option).decode().strip(), expected)

    def test_resource_project(self):
        project = self.root / "sample"
        shutil.copytree(
            ROOT / "examples/resources",
            project,
            ignore=shutil.ignore_patterns("target", "Cone.lock"),
        )
        # A diamond. The app supplies one shared provider, two libraries request
        # the same file. The leaf has an external config and a platform filter.
        for name in ("theme", "first", "second"):
            lib = self.root / name
            (lib / "src").mkdir(parents=True)
            (lib / "src/lib.scoop").write_text(
                f"package example.{name}\nfun value(): Int = 1\n"
            )
            text = f"schema=1\n[cone]\ngroup='example'\nname='{name}'\nversion='1.0.0'\nkind='library'\n"
            if name == "theme":
                (lib / "ui.txt").write_text("test")
                (lib / "Bundle.toml").write_text(
                    "[bundle]\nschema=1\n[[bundle.requires]]\nkind='resource'\nfrom='ui.txt'\n"
                    "[[bundle.requires]]\nkind='library'\nprovider='absent'\nfrom='skip'\nwhen.os='ios'\n"
                    "[bundle.linux.deb]\ndepends=['libc6', 'libz1 | zlib1g']\n"
                    "[bundle.linux.rpm]\nrequires=['(zlib or zlib-ng-compat)']\n"
                )
                text += "[tool.bundle]\nconfig='Bundle.toml'\n"
            else:
                text += (
                    "[dependencies]\n'example:theme'={path='../theme',version='1.0.0'}\n"
                    "[tool.bundle]\nschema=1\n[[tool.bundle.requires]]\nkind='resource'\n"
                    "from='message.txt'\nprovider='common'\n"
                    "[tool.bundle.linux.deb]\ndepends=[' libc6 ']\n"
                    "[tool.bundle.linux.rpm]\nrequires=['(zlib or zlib-ng-compat)']\n"
                )
            (lib / "Cone.toml").write_text(text)
        manifest = project / "Cone.toml"
        manifest.write_text(
            manifest.read_text().replace(
                "[dependencies]",
                "[dependencies]\n'example:first'={path='../first',version='1.0.0'}\n"
                "'example:second'={path='../second',version='1.0.0'}",
            )
            + "\n[[tool.bundle.providers]]\nname='common'\npath='assets'\n"
        )
        flags = [project, "-p", "dev.scoop.bundle:resource-app"]
        expected = {
            "Darwin": ["app"],
            "Linux": ["deb", "rpm", "appimage"],
            "Windows": ["nsis", "msi"],
        }[OS]
        records = self.cli(*flags)
        self.assertEqual([row["format"] for row in records], expected)
        self.assertTrue(all(not row["reused"] for row in records))
        self.assertTrue(all(row["target"] == TARGET for row in records))
        self.assertTrue(all(row["reused"] for row in self.cli(*flags)))
        for row in records:
            output = Path(row["output"])
            fmt = row["format"]
            dest = self.root / fmt
            dest.mkdir()
            if fmt == "app":
                run("codesign", "--verify", "--strict", "--deep", output)
                with (output / "Contents/Info.plist").open("rb") as f:
                    self.assertEqual(
                        plistlib.load(f)["CFBundleIdentifier"], "dev.scoop.resource-app"
                    )
                app = output / "Contents/MacOS/resource-app"
            elif fmt == "deb":
                self.assertEqual(
                    run("dpkg-deb", "-f", output, "Depends").strip(),
                    b"libc6, libz1 | zlib1g",
                )
                run("dpkg-deb", "-x", output, dest)
                app = dest / "usr/bin/resource-app"
            elif fmt == "rpm":
                requires = run("rpm", "-qp", "--requires", output)
                self.assertEqual(requires.count(b"(zlib or zlib-ng-compat)"), 1)
                run("cpio", "-idm", input=run("rpm2cpio", output), cwd=dest)
                app = dest / "usr/bin/resource-app"
            elif fmt == "appimage":
                run(output, "--appimage-extract", cwd=dest)
                app = dest / "squashfs-root/AppRun"
            elif fmt == "nsis":
                run("7z", "x", "-y", output, "-o" + str(dest))
                app = next(dest.rglob("resource-app.exe"))
            else:
                run("msiexec", "/a", output, "/qn", "TARGETDIR=" + str(dest))
                app = next(dest.rglob("resource-app.exe"))
            extracted = output if fmt == "app" else dest
            for owner, leaf in [
                ("theme", "ui.txt"),
                ("first", "message.txt"),
                ("second", "message.txt"),
            ]:
                self.assertEqual(
                    len(list(extracted.rglob(f"cones/example/{owner}/{leaf}"))), 1
                )
            self.assertEqual(
                run(app, cwd=self.root).strip(), b"Hello from a bundled Scoop resource!"
            )
        one = [*flags, "--format", expected[0], "--format", expected[0]]
        leaf = self.root / "theme/ui.txt"
        stamp = leaf.stat()
        leaf.write_text("next")
        os.utime(leaf, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertFalse(self.cli(*one)[0]["reused"])
        (project / "assets/message.txt").write_text("new content", encoding="utf-8")
        (changed,) = self.cli(*one)
        self.assertFalse(changed["reused"])
        self.assertFalse(self.cli(*one, "--force")[0]["reused"])
        self.assertTrue(self.cli(*one)[0]["reused"])

    @unittest.skipIf(OS == "Windows", "POSIX process fixture")
    def test_driver_progress_and_environment(self):
        (self.root / "Cone.toml").write_text(
            "schema=1\n[cone]\ngroup='example'\nname='app'\nversion='1.0.0'\n"
            "kind='executable'\n[tool.bundle]\nschema=1\nidentifier='org.example.app'\n"
        )
        driver = self.root / "driver"
        driver.write_text("""#!/bin/sh
set -eu
test "$BUNDLE_TEST_INHERITED" = present
test "$1" = --sysroot
echo " $* " | grep -q ' -p example:app '
test "$3" = build
echo " $* " | grep -q ' --result-json '
echo 'Compiling example:app:1.0.0' >&2
grep -q '^Compiling example:app:1.0.0$' progress.log
echo 'error[E0501]: type mismatch' >&2
exit 1
""")
        driver.chmod(0o755)
        log = self.root / "progress.log"
        with log.open("wb") as f:
            result = subprocess.run(
                [
                    BIN,
                    "--scoop",
                    driver,
                    "--sysroot",
                    self.root,
                    "-p",
                    "example:app",
                    "--message-format",
                    "json",
                ],
                cwd=self.root,
                check=False,
                stdout=subprocess.PIPE,
                stderr=f,
                env={**os.environ, "BUNDLE_TEST_INHERITED": "present"},
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(
            log.read_text().startswith(
                "Compiling example:app:1.0.0\nerror[E0501]: type mismatch\n"
            ),
            log.read_text(),
        )
        error = json.loads(result.stdout)
        self.assertEqual(error["kind"], "bundle-error")
        self.assertIn("Scoop build failed", error["message"])

    def test_native_dependencies_and_failure(self):
        vendor = self.root / "private libraries"
        vendor.mkdir()
        main = self.root / ("original app.exe" if OS == "Windows" else "original app")
        (self.root / "side.c").write_text("int side(void) { return 41; }\n")
        (self.root / "answer.c").write_text(
            "int side(void); int answer(void) { return side() + 1; }\n"
        )
        (self.root / "main.c").write_text(
            '#include <stdio.h>\nint answer(void); int main(void) { printf("%d", answer()); return 0; }\n'
        )
        if OS == "Linux":
            fmt = "deb"
            side = vendor / "libSide.so.1"
            answer = vendor / "libAnswer.so.1"
            run(
                "cc",
                "-fPIC",
                "-shared",
                "side.c",
                "-Wl,-soname,libSide.so.1",
                "-o",
                side,
                cwd=self.root,
            )
            run(
                "cc",
                "-fPIC",
                "-shared",
                "answer.c",
                side,
                "-Wl,-soname,libAnswer.so.1",
                f"-Wl,-rpath,{vendor}",
                "-o",
                answer,
                cwd=self.root,
            )
            run(
                "cc",
                "main.c",
                answer,
                f"-Wl,-rpath,{vendor}",
                "-o",
                main,
                cwd=self.root,
            )
        elif OS == "Darwin":
            fmt = "app"
            side = vendor / "libSide.dylib"
            answer = vendor / "libAnswer.dylib"
            run("cc", "-dynamiclib", "side.c", "-o", side, cwd=self.root)
            run("cc", "-dynamiclib", "answer.c", side, "-o", answer, cwd=self.root)
            run("cc", "main.c", answer, "-o", main, cwd=self.root)
        else:
            fmt = "nsis"
            for lib, extra in [("side", []), ("answer", ["side.lib"])]:
                run(
                    "cl",
                    "/nologo",
                    "/LD",
                    "/MT",
                    self.root / f"{lib}.c",
                    *extra,
                    "/link",
                    f"/export:{lib}",
                    cwd=vendor,
                )
            run(
                "cl",
                "/nologo",
                "/MT",
                self.root / "main.c",
                "answer.lib",
                "/Fe:" + str(main),
                cwd=vendor,
            )
        cfg = self.root / "bundle.toml"
        text = """[bundle]
schema=1
name='native-demo'
version='1.2.3'
identifier='org.example.native-demo'
description='Dependency test'
library-search-paths=['private libraries']
[bundle.linux.deb]
maintainer='Example <test@example.org>'
[bundle.windows]
vc-runtime='system'
"""
        cfg.write_text(text)
        args = [
            "--config",
            cfg,
            "--executable",
            main,
            "--target",
            TARGET,
            "--format",
            fmt,
        ]
        (row,) = self.cli(*args)
        self.assertEqual(row["profile"], "prebuilt")
        artifact = Path(row["output"])
        self.assertTrue(self.cli(*args)[0]["reused"])
        invalid = "deb" if OS == "Darwin" else "app"
        mixed = self.cli(*args, "--format", invalid, success=False)
        self.assertEqual([x["kind"] for x in mixed[:2]], ["bundle", "bundle-error"])
        cfg.write_text(
            text + "\n[[bundle.files]]\nkind='resource'\nfrom='missing'\nto='bad'\n"
        )
        self.cli(*args, success=False)
        if OS == "Darwin":
            app = artifact / "Contents/MacOS/native-demo"
            self.assertTrue((artifact / "Contents/Frameworks/libSide.dylib").is_file())
            self.assertNotIn(str(vendor).encode(), run("otool", "-L", app))
        elif OS == "Linux":
            run("dpkg-deb", "-x", artifact, self.root / "files")
            app = self.root / "files/usr/bin/native-demo"
            self.assertTrue(
                (
                    self.root / "files/usr/lib/org.example.native-demo/lib/libSide.so.1"
                ).is_file()
            )
            self.assertIn(b"$ORIGIN", run("patchelf", "--print-rpath", app))
        else:
            run("7z", "x", "-y", artifact, "-o" + str(self.root / "files"))
            app = next((self.root / "files").rglob("native-demo.exe"))
            self.assertTrue((app.parent / "side.dll").is_file())
        self.assertEqual(run(app, cwd=self.root), b"42")


if __name__ == "__main__":
    unittest.main(verbosity=2)
