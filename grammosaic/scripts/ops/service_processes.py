"""Manage only the two PM2 registrations belonging to this workbench."""

import hashlib
import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

NAME = "grammosaic-internal"
FRONTEND = "grammosaic-frontend"
APPS = (NAME, FRONTEND)
# An in-flight CUDA weight transfer can outlast normal request shutdown.
STOP_SECONDS = 150


def process_directory(pid):
    if pid <= 0:
        raise RuntimeError("PM2 returned an invalid online PID")
    return Path(f"/proc/{pid}/cwd")


def process_environment():
    # No inherited API keys, desktop CODEX_HOME or interactive proxy credentials.
    return {
        key: os.environ[key]
        for key in (
            "HOME", "PATH", "LANG", "PM2_HOME", "GRAMMOSAIC_SECRETS_FILE",
            "CUDA_VISIBLE_DEVICES", "GRAMMOSAIC_INSTALL_ENV",
        )
        if key in os.environ
    }


class Services:
    def __init__(self, root, env):
        self.root = root.resolve()
        self.env = env
        self.pm2 = shutil.which("pm2")
        if not self.pm2:
            raise RuntimeError("PM2 is required for the internal service")
        self.definition = self.root / "internal-service.json"
        # Keep the initial daemon startup banner out of jlist.
        self.run("ping")

    def run(self, *args, check=True):
        return subprocess.run(
            [self.pm2, *args], env=self.env, capture_output=True, text=True, check=check,
            timeout=STOP_SECONDS + 15,
        )

    def _owned(self, rows):
        # PM2 save replaces the daemon-wide list, including unrelated registrations.
        if not isinstance(rows, list):
            raise RuntimeError("Invalid PM2 process list")
        result = {}
        for row in rows:
            name = row["name"]
            info = row.get("pm2_env", row)
            if name not in APPS or name in result or info.get("name", name) != name:
                raise RuntimeError("Publication requires a dedicated PM2 home")
            if Path(info["pm_cwd"]) != self.root / "current-release":
                raise RuntimeError(f"PM2 service belongs to another installation: {name}")
            result[name] = row
        return result

    def _live(self):
        return self._owned(json.loads(self.run("jlist").stdout))

    def _checked(self):
        snapshot = {}
        for name, row in self._live().items():
            info = row["pm2_env"]
            if info["status"] not in ("online", "stopped"):
                raise RuntimeError(f"Unstable PM2 service: {name}")
            if info["status"] == "online":
                # The configured cwd is a symlink. A running process retains the
                # original directory even after the link has been replaced.
                actual = process_directory(int(row["pid"]))
                if not actual.samefile(self.root / "current-release"):
                    raise RuntimeError(f"PM2 process has the wrong release: {name}")
            snapshot[name] = info
        return snapshot

    def states(self):
        return {name: info["status"] for name, info in self._checked().items()}

    def saved(self, *, required=False, sync=False):
        home = Path(self.env.get("PM2_HOME") or Path(self.env["HOME"]) / ".pm2")
        result = []
        for filename in ("dump.pm2", "dump.pm2.bak"):
            path = home / filename
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise RuntimeError(f"Invalid PM2 recovery file: {filename}")
            if required or sync or path.exists():
                try:
                    with path.open("rb") as stream:
                        result.append(self._owned(json.load(stream)))
                        if sync:
                            os.fsync(stream.fileno())
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise RuntimeError(f"Invalid PM2 recovery file: {filename}") from exc
        if sync:
            # A successful `pm2 save` need not flush either file or its directory.
            fd = os.open(home, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return result

    def persist(self, expected):
        """Verify the registrations PM2 will use even if its primary dump is lost."""
        current = self._checked()
        if {name: info["status"] for name, info in current.items()} != expected:
            raise RuntimeError("PM2 state changed before save")
        self.saved()
        # Each save backs up the previous primary. Without --force an empty
        # list can leave the previous installation in place despite exit 0.
        for _ in range(2):
            self.run("save", "--force")

        def launch_settings(entries):
            keys = (
                "status", "pm_cwd", "pm_exec_path", "exec_interpreter", "args",
                "autostart", "autorestart", "kill_timeout", "restart_delay", "env",
            )
            return {
                name: {key: item.get(key) for key in (*keys, *item["env"])}
                for name, item in entries.items()
            }

        for snapshot in [*self.saved(sync=True), self._checked()]:
            if launch_settings(snapshot) != launch_settings(current):
                raise RuntimeError("Saved PM2 configuration differs from the live services")

    def stop(self, existing):
        # Close the API listener first. It drains admitted requests on SIGINT.
        for name in APPS:
            if existing.get(name) == "online":
                self.run("stop", name)

    def start(self, name, definition=None):
        self.run("start", str(definition or self.definition), "--only", name)

    def remove(self):
        owned = self._live()
        for name in reversed(APPS):
            if name in owned:
                self.run("delete", name)
        if self._live():
            raise RuntimeError("Could not remove published PM2 registrations")

    def restore(self, existing, scratch):
        """Recreate stopped registrations without ever starting their application."""
        present = self.states()
        for name, state in existing.items():
            if present.get(name) == state:
                continue
            if state == "online":
                self.start(name)
                continue
            original = json.loads(self.definition.read_bytes())
            entry = next(item for item in original["apps"] if item["name"] == name)
            # PM2 ignores --no-autostart with an ecosystem file.
            stopped = scratch / "stopped.json"
            stopped.write_text(json.dumps({"apps": [{**entry, "autostart": False}]}))
            self.start(name, stopped)
        if self.states() != existing:
            raise RuntimeError("Failed to restore previous PM2 service states")


def check_endpoints(release, frontend_port, backend_port, *, timeout=90, active=APPS):
    """Reject a responding proxy connected to a different release or an old homepage."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    targets = []
    if NAME in active:
        targets.append((backend_port, "/openapi.json"))
    if FRONTEND in active:
        targets.append((frontend_port, "/"))
        digest = hashlib.sha256((release / "frontend/dist/index.html").read_bytes()).digest()
        if NAME in active:
            targets.append((frontend_port, "/openapi.json"))
    deadline = time.monotonic() + timeout
    for port, path in targets:
        url = f"http://127.0.0.1:{port}{path}"
        while True:
            try:
                with opener.open(url, timeout=3) as response:
                    if response.status == 200 and response.geturl() == url:
                        if path == "/":
                            if hashlib.sha256(response.read()).digest() == digest:
                                break
                        elif response.headers.get("X-Grammosaic-Release") == release.name:
                            break
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"Published endpoint did not become healthy for {release.name}: {url}"
                )
            time.sleep(0.5)
