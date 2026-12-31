"""_probe_bind (#685): TIME_WAIT leftovers pass, a live listener still fails."""

import socket

import pytest

from wingman.mcp_server import _probe_bind


def _time_wait_port() -> int:
    """A port whose only trace is a server-side connection in TIME_WAIT.

    The server end closes first, as on 'systemctl stop', so the TIME_WAIT
    entry sits on the server's own port, which is what blocked a restart.
    """
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port))
    served, _ = listener.accept()
    served.close()  # server closes first: its end enters TIME_WAIT
    client.recv(1)  # sees the FIN
    client.close()
    listener.close()
    return port


def test_a_port_with_only_time_wait_connections_passes() -> None:
    port = _time_wait_port()
    plain = socket.socket()
    try:
        plain.bind(("127.0.0.1", port))
    except OSError:
        pass  # the state this test is about: a bare bind is refused
    else:
        plain.close()
        pytest.skip("this kernel let a bare bind through, so TIME_WAIT is not reproduced")
    plain.close()
    _probe_bind("127.0.0.1", port)  # must not exit


def test_a_port_with_a_live_listener_still_fails(capsys: pytest.CaptureFixture[str]) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        with pytest.raises(SystemExit):
            _probe_bind("127.0.0.1", port)
    assert "cannot bind" in capsys.readouterr().err
