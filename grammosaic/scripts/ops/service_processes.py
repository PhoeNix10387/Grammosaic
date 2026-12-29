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

    def states(self):
        result = {}
        for process in json.loads(self.run("jlist").stdout):
            name = process["name"]
            if name not in APPS:
                continue
            info = process["pm2_env"]
            status = info["status"]
            if name in result or status not in ("online", "stopped"):
                raise RuntimeError(f"Ambiguous or unstable PM2 service: {name}")
            if Path(info["pm_cwd"]).resolve() != (self.root / "current-release").resolve():
                raise RuntimeError(f"PM2 service belongs to another release: {name}")
            result[name] = status
        return result

    def stop(self, existing):
        # Close the API listener first. It drains admitted requests on SIGINT.
        for name in APPS:
            if existing.get(name) == "online":
                self.run("stop", name)

    def start(self, name, definition=None):
        self.run("start", str(definition or self.definition), "--only", name)

    def remove(self):
        for name in reversed(APPS):
            self.run("delete", name, check=False)

    def restore(self, existing, scratch):
        """Recreate stopped registrations without ever starting their application."""
        for name, state in existing.items():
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
