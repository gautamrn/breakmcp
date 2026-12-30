"""Start one local benchmark server inside the current folder.

Usage: python launch.py <server>
BreakMCP runs this with --files, so the current folder is a temporary copy.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
# All that a server which can print its environment gets to see.
BARE_ENV = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")


def manifest() -> dict:
    return yaml.safe_load((HERE / "servers.yaml").read_text(encoding="utf-8"))


def site_url() -> str:
    return f"http://127.0.0.1:{manifest()['site_port']}"


def venv_bin(folder: Path, name: str) -> Path:
    if os.name == "nt":
        return folder / "Scripts" / f"{name}.exe"
    return folder / "bin" / name


def command_for(name: str, spec: dict) -> list[str]:
    home = CACHE / "pkgs" / name
    if "pypi" in spec:
        return [str(venv_bin(home, spec["pypi"]))]
    package = home / "node_modules" / spec["npm"]
    entry = json.loads((package / "package.json").read_text(encoding="utf-8"))["bin"]
    if isinstance(entry, dict):
        entry = next(iter(entry.values()))
    return [shutil.which("node") or "node", str(package / entry)]


def main(name: str, own_copy: str | None = None) -> int:
    """`own_copy` is for `generate`, which starts servers where it was run."""
    if own_copy is None:
        return start(name, Path.cwd().resolve())
    from breakmcp.sandbox import fresh_copy

    with fresh_copy(Path(own_copy)) as copy:
        return start(name, copy)


def start(name: str, cwd: Path) -> int:
    spec = manifest()["servers"][name]
    # Refuse to start anywhere but in a copy that BreakMCP made.
    if not cwd.parent.name.startswith("breakmcp-"):
        sys.exit("launch.py only starts servers in a temporary copy made by --files")

    def fill(text: str) -> str:
        return text.replace("{cwd}", str(cwd)).replace("{site}", site_url())

    env = dict(os.environ)
    if spec.get("bare_env"):
        env = {key: env[key] for key in BARE_ENV if key in env}
    if name == "git":
        env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    env |= {key: fill(value) for key, value in spec.get("env", {}).items()}
    args = [fill(arg) for arg in spec.get("args", [])]
    command = [*command_for(name, spec), *args]
    return subprocess.run(command, env=env, cwd=cwd, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
