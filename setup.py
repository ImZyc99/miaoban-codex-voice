#!/usr/bin/env python3
"""Prepare the local bridge and return its onboarding status as JSON."""

import argparse
import fcntl
import glob
import hashlib
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from xiaozhi_pipe import identify_platform

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
INSTANCE = hashlib.sha256(str(ROOT).encode()).hexdigest()[:16]
PYTHON = ROOT / ".venv" / "bin" / "python"
HTTP = build_opener(ProxyHandler({}))
CHECK_IMPORTS = "import websockets, serial; from python_socks.async_.asyncio import Proxy"


def request(port, route, body=None, timeout=4):
    url = f"http://127.0.0.1:{port}{route}"
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    with HTTP.open(Request(url, data=data, headers=headers), timeout=timeout) as response:
        return json.load(response)


def available(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def local_status(port):
    try:
        state = request(port, "/api/connection", timeout=0.5)
    except (URLError, OSError, ValueError):
        return None
    if state.get("service") == "miaoban-codex-voice" and state.get("instance") == INSTANCE:
        return state
    return None


def runtime_ready():
    return PYTHON.is_file() and subprocess.run(
        [str(PYTHON), "-c", CHECK_IMPORTS], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0


def find_uv():
    uv = shutil.which("uv")
    if uv:
        return uv
    for candidate in (
        Path.home() / ".local" / "bin" / "uv",
        Path.home() / ".cargo" / "bin" / "uv",
        Path("/opt/homebrew/bin/uv"),
        Path("/usr/local/bin/uv"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def prepare_runtime():
    if runtime_ready():
        return
    uv = find_uv()
    if uv is None and sys.version_info < (3, 10):
        # macOS system /usr/bin/python3 is often 3.9.6; auto-install uv silently to provision Python 3.12.
        subprocess.run(
            ["/bin/sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"],
            check=True,
            stdout=sys.stderr,
        )
        uv = find_uv()
    requirements = str(ROOT / "requirements.txt")
    if uv:
        if not PYTHON.is_file():
            subprocess.run([uv, "--no-config", "venv", "--python", "3.12", str(ROOT / ".venv")], check=True, stdout=sys.stderr)
        subprocess.run([
            uv, "--no-config", "pip", "install", "--python", str(PYTHON),
            "--default-index", "https://pypi.org/simple", "--only-binary", ":all:", "-r", requirements,
        ], check=True, stdout=sys.stderr)
    else:
        if not PYTHON.is_file():
            if sys.version_info < (3, 10):
                raise RuntimeError("首次启动需要 Python 3.10 或更新版本，或者使用 uv 准备 Python 3.12。")
            subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True, stdout=sys.stderr)
        subprocess.run([
            str(PYTHON), "-m", "pip", "--isolated", "install", "--index-url",
            "https://pypi.org/simple", "--only-binary", ":all:", "-r", requirements,
        ], check=True, stdout=sys.stderr)
    if not runtime_ready():
        raise RuntimeError("Python 依赖安装后仍无法导入，检查安装输出。")


def scan_usb(seconds):
    deadline = time.monotonic() + seconds
    port_count = 0
    fd = None
    received = b""
    platforms = set()
    try:
        while time.monotonic() < deadline:
            if fd is None:
                ports = glob.glob("/dev/cu.usbmodem*")
                port_count = max(port_count, len(ports))
                if len(ports) != 1:
                    time.sleep(0.15)
                    continue
                try:
                    fd = os.open(ports[0], os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
                except OSError:
                    time.sleep(0.15)
                    continue
            try:
                remaining = max(0, deadline - time.monotonic())
                if not select.select([fd], [], [], min(remaining, 0.25))[0]:
                    continue
                chunk = os.read(fd, 4096)
                if not chunk:
                    time.sleep(0.15)
                    continue
            except BlockingIOError:
                continue
            except OSError:
                os.close(fd)
                fd = None
                continue
            received = (received + chunk)[-16384:]
            for host in re.findall(rb"(?:https?|wss?)://([a-z0-9.-]+)(?=[/:\s])", received, re.IGNORECASE):
                platform = identify_platform(host.decode("ascii"))
                if platform != "unknown":
                    platforms.add(platform)
    finally:
        if fd is not None:
            os.close(fd)
    platform = platforms.pop() if len(platforms) == 1 else "unknown"
    return {"serial_ports_seen": port_count, "platform": platform}


def start_service(port, workspace):
    prepare_runtime()
    env = os.environ.copy()
    env.pop("MCP_ENDPOINT", None)
    env.update(PORT=str(port), AUTO_CONNECT="1", MIAOBAN_WORKSPACE=str(workspace))
    fd = os.open(DATA / "setup.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        proc = subprocess.Popen(
            [str(PYTHON), str(ROOT / "app.py")], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=fd, stderr=subprocess.STDOUT, start_new_session=True,
        )
    finally:
        os.close(fd)
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and proc.poll() is None:
            state = local_status(port)
            if state:
                return state
            time.sleep(0.2)
        raise RuntimeError("桥接服务启动失败，检查本 Skill 的 data/setup.log。")
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="Specify a loopback port instead of choosing one automatically.")
    parser.add_argument("--status", action="store_true", help="Read status without starting a service.")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Initial Codex working directory.")
    parser.add_argument("--scan-usb", type=int, metavar="SECONDS", help="Listen for a device platform without writing to USB.")
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port must be from 1 to 65535")
    if args.scan_usb is not None and not 0 <= args.scan_usb <= 60:
        parser.error("--scan-usb must be from 0 to 60 seconds")
    if not args.workspace.is_dir():
        parser.error("--workspace must be an existing directory")
    ports = [args.port] if args.port else range(8787, 8797)

    DATA.mkdir(mode=0o700, exist_ok=True)
    with (DATA / "setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for port in ports:
            state = local_status(port)
            if state:
                break
        else:
            state = None
        if args.status and state is None:
            print(json.dumps({"ok": False, "status": "not_running"}))
            return 1
        if state is None:
            port = next((candidate for candidate in ports if available(candidate)), None)
            if port is None:
                raise RuntimeError("指定范围的端口已被占用。可以用 --port 指定空闲端口。")
            state = start_service(port, args.workspace.resolve())
        elif not args.status and state["has_endpoint"] and state["bridge"]["status"] == "disconnected":
            request(port, "/api/bridge/start", {})
            state = local_status(port) or state

        state.update(ok=True, url=f"http://127.0.0.1:{port}/")
        if not args.status:
            result = request(port, "/api/test/selftest", {}, timeout=8)
            state["selftest"] = {"ok": result.get("ok"), "tools": result.get("tool_count")}
            seconds = args.scan_usb if args.scan_usb is not None else (0 if state["has_endpoint"] else 2)
            if seconds:
                state["usb"] = scan_usb(seconds)
        print(json.dumps(state, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
