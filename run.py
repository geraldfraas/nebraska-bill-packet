"""Local launcher: starts one service on 127.0.0.1 and opens the browser.

Usage: python run.py [--port N] [--no-browser] [--self-test]
Stop it with Ctrl+C in this window, or by closing the window.
"""

import argparse
import asyncio
import importlib.util
import socket
import sys
import threading
import time
import webbrowser

MIN_PYTHON = (3, 11)
HOST = "127.0.0.1"
REQUIRED = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "httpx": "httpx",
    "bs4": "beautifulsoup4",
    "pypdf": "pypdf",
}
SETUP_HELP = (
    "Run start.bat (it installs what is missing), or from this folder run:\n"
    "  py -m venv .venv\n"
    "  .\\.venv\\Scripts\\python.exe -m pip install -e .\n"
    "  .\\.venv\\Scripts\\python.exe run.py"
)


class LauncherError(Exception):
    """A problem with a readable, user-facing explanation."""


def check_python(version=sys.version_info) -> None:
    if tuple(version[:2]) < MIN_PYTHON:
        found = f"{version[0]}.{version[1]}"
        raise LauncherError(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer is required, but this is Python "
            f"{found}. Install a current Python from https://www.python.org/downloads/ and "
            "run start.bat again."
        )


def check_dependencies(find_spec=importlib.util.find_spec) -> None:
    missing = [package for module, package in REQUIRED.items() if find_spec(module) is None]
    if missing:
        raise LauncherError(
            "Required packages are not installed: " + ", ".join(missing) + ".\n" + SETUP_HELP
        )


def bind_socket(start_port: int, attempts: int = 20) -> socket.socket:
    """Bind a loopback-only socket, trying consecutive ports if one is taken."""
    last_error = None
    for port in range(start_port, min(start_port + attempts, 65536)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((HOST, port))
            # Listening now (not at server start) makes the port claim visible to other copies.
            sock.listen(128)
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
    raise LauncherError(
        f"Could not open a local port starting at {start_port} ({last_error}). "
        "Close other copies of this program, or choose another with --port 8100."
    )


def _open_browser_when_ready(server, url: str) -> None:
    for _ in range(300):
        if server.started:
            webbrowser.open(url)
            return
        if server.should_exit:
            return
        time.sleep(0.1)


def _check_http(base: str) -> None:
    import urllib.error
    import urllib.request

    with urllib.request.urlopen(base + "/", timeout=5) as response:
        body = response.read().decode("utf-8")
        if response.status != 200 or "Nebraska Bill Packet" not in body:
            raise LauncherError("Self-test: the page did not load correctly.")
    request = urllib.request.Request(base + "/", headers={"Host": "evil.example"})
    try:
        urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as exc:
        if exc.code != 403:
            raise LauncherError(f"Self-test: wrong Host was answered with {exc.code}.") from exc
    else:
        raise LauncherError("Self-test: a request with a foreign Host header was accepted.")


async def _self_test(server, sock, base: str) -> None:
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(100):
            if server.started or task.done():
                break
            await asyncio.sleep(0.1)
        if not server.started:
            raise LauncherError("Self-test: the service did not start.")
        await asyncio.get_running_loop().run_in_executor(None, _check_http, base)
    finally:
        server.should_exit = True
        await task


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Nebraska Bill Packet local app")
    parser.add_argument("--port", type=int, default=8000, help="first port to try (default 8000)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--self-test", action="store_true", help="start, check, and stop")
    parser.add_argument("--reinstall", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        check_python()
        if not 1 <= args.port <= 65535:
            raise LauncherError("--port must be between 1 and 65535.")
        check_dependencies()
        import uvicorn

        from backend.app.main import create_app
        from backend.app.settings import ServiceSettings

        sock = bind_socket(args.port)
        port = sock.getsockname()[1]
        try:
            app = create_app(ServiceSettings(port=port))
        except RuntimeError as exc:
            sock.close()
            raise LauncherError(f"{exc}. Re-download the project folder and try again.") from exc
        base = f"http://{HOST}:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host=HOST, port=port, log_level="info", access_log=False)
        )
        if args.self_test:
            asyncio.run(_self_test(server, sock, base))
            print("Self-test passed.")
            return 0
        print(f"Nebraska Bill Packet is running at {base}")
        print("Keep this window open while you use it.")
        print("To stop: press Ctrl+C here (or close this window). To restart: run start.bat again.")
        if not args.no_browser:
            threading.Thread(
                target=_open_browser_when_ready, args=(server, base), daemon=True
            ).start()
        asyncio.run(server.serve(sockets=[sock]))
        print("Stopped.")
        return 0
    except LauncherError as exc:
        print(f"\nCould not start: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
