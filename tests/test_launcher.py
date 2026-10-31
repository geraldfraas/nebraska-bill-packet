import socket

import pytest

import run


def test_python_version_gate():
    run.check_python((3, 11, 0))
    run.check_python((3, 13, 1))
    with pytest.raises(run.LauncherError, match=r"3\.11 or newer.*3\.10"):
        run.check_python((3, 10, 9))


def test_missing_dependencies_are_named_with_setup_help():
    def find_spec(name):
        return None if name in ("fastapi", "pypdf") else object()

    with pytest.raises(run.LauncherError) as err:
        run.check_dependencies(find_spec)
    message = str(err.value)
    assert "fastapi" in message and "pypdf" in message and "uvicorn" not in message
    assert "start.bat" in message


def test_bind_socket_is_loopback_only_and_skips_busy_ports():
    first = run.bind_socket(18000)
    try:
        taken = first.getsockname()
        assert taken[0] == "127.0.0.1"
        second = run.bind_socket(taken[1])
        try:
            assert second.getsockname()[1] != taken[1]
            assert second.getsockname()[0] == "127.0.0.1"
        finally:
            second.close()
    finally:
        first.close()


def test_bind_socket_reports_exhausted_ports():
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    try:
        with pytest.raises(run.LauncherError, match="Could not open a local port"):
            run.bind_socket(port, attempts=1)
    finally:
        holder.close()


def test_main_reports_invalid_port_without_traceback(capsys):
    assert run.main(["--port", "0"]) == 1
    assert "--port must be between 1 and 65535" in capsys.readouterr().err
