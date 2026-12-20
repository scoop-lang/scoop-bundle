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
                run("dpkg-deb", "-x", output, dest)
                app = dest / "usr/bin/resource-app"
            elif fmt == "rpm":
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
            self.assertEqual(
                run(app, cwd=self.root).strip(), b"Hello from a bundled Scoop resource!"
            )
        one = [*flags, "--format", expected[0], "--format", expected[0]]
        (project / "assets/message.txt").write_text("new content", encoding="utf-8")
        (changed,) = self.cli(*one)
        self.assertFalse(changed["reused"])
        self.assertFalse(self.cli(*one, "--force")[0]["reused"])
        self.assertTrue(self.cli(*one)[0]["reused"])

    @unittest.skipIf(OS == "Windows", "POSIX process fixture")
    def test_driver_progress_and_environment(self):
        member = {
            "coordinate": "example:app:1.0.0",
            "kind": "executable",
            "selected": True,
            "manifest": str(self.root / "Cone.toml"),
            "metadata": {},
            "tool": {"bundle": {"toml": "schema=1\nidentifier='org.example.app'\n"}},
        }
        (self.root / "members.json").write_text(
            json.dumps({"format": 19, "root": str(self.root), "members": [member]})
        )
        driver = self.root / "driver"
        driver.write_text("""#!/bin/sh
set -eu
test "$BUNDLE_TEST_INHERITED" = present
test "$1" = --sysroot
echo " $* " | grep -q ' -p example:app '
if test "$3" = pm; then exec cat members.json; fi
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
