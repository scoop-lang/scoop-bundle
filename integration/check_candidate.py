"""Check the published source archives in isolation before the library is public."""

import functools
import http.server
import os
import subprocess
import tempfile
import threading
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def check(tmp):
    registry = tmp / "registry"
    out = tmp / "out"
    run("scoop-pm", "package", ".", "--workspace", "--offline", "--target-dir", out)
    run("scoop-pm", "registry", "init", "--root", registry)
    for member in ["scoop.project", "."]:
        cone = tomllib.loads((ROOT / member / "Cone.toml").read_text())["cone"]
        group, name, version = (cone[k] for k in ("group", "name", "version"))
        archive = out / "package" / group / name / (version + ".tar.zst")
        run("scoop-pm", "registry", "add", "--root", registry, archive)
        package = tmp / name
        package.mkdir()
        run("tar", "-xf", archive, "-C", package)
        manifest = tomllib.loads((package / "Cone.toml").read_text())
        assert "workspace" not in manifest
        assert all(
            (package / f).is_file()
            for f in ("README.md", "LICENSE-APACHE", "LICENSE-MIT")
        )
        if member == "scoop.project":
            lib_version = version
            assert "scoop:scoop-bundle" not in manifest["dependencies"]
        else:
            dep = manifest["dependencies"]["scoop:scoop.project"]
            assert dep == {
                "version": lib_version,
                "registry": "https://registry.scoop-lang.org/",
            }
            assert not (package / "scoop.project").exists()

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(registry)
        ),
    )
    with server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/"
            overrides = "\n[overrides]\n" + "".join(
                f"'{name}'={{registry='https://registry.scoop-lang.org/'}}\n"
                for name in tomllib.loads(
                    (ROOT / "scoop.project/Cone.toml").read_text()
                )["dependencies"]
            )
            project = tmp / "consumer"
            (project / "src").mkdir(parents=True)
            (project / "Cone.toml").write_text(
                "schema=1\n[cone]\ngroup='example'\nname='check'\nversion='1.0.0'\n"
                "kind='executable'\n[dependencies]\n"
                f"'scoop:scoop.project'={{version='={lib_version}',registry='{url}'}}\n"
                + overrides
            )
            (project / "src/main.scoop").write_text(
                "package example\nimport scoop.project.*\n"
                "fun main() {\n val ws=Workspace.open()\n"
                " println(ws.readLockfile().resolutions[0L].root)\n}\n"
            )
            env = dict(os.environ, SCOOP_PACKAGE_CACHE_DIR=str(tmp / "cache"))
            out = subprocess.check_output(
                ["scoop", "run", ".", "--release"], cwd=project, env=env
            )
            assert out.strip() == b"example:check:1.0.0", out
            assert url in (project / "Cone.lock").read_text()
            # Redirect only this dependency in the disposable unpacked CLI.
            path = tmp / "scoop-bundle" / "Cone.toml"
            text = path.read_text()
            key = '[dependencies."scoop:scoop.project"]'
            head, tail = text.split(key)
            path.write_text(
                head + key + tail.replace(dep["registry"], url, 1) + overrides
            )
            run("scoop", "check", path, "--release")
        finally:
            server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
