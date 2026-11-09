"""Verify a stalled authenticated transport cannot exceed the helper deadline."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

if os.getuid() != 0 or subprocess.run(["munge", "-n"], capture_output=True).returncode:
    sys.exit(77)

with socket.socket() as listener, tempfile.TemporaryDirectory() as directory:
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    received = threading.Event()
    def stall():
        connection, _ = listener.accept()
        with connection:
            connection.recv(65536)
            received.set()
            threading.Event().wait(2)
    worker = threading.Thread(target=stall, daemon=True)
    worker.start()
    config = Path(directory) / "plugin.conf"
    config.write_text("[gateway]\nhost=127.0.0.1\n"
                      f"port={listener.getsockname()[1]}\n"
                      "request_timeout_ms=250\nconnect_timeout_ms=100\n"
                      "expected_munge_uid=0\n[resource \"test\"]\nservice_id=test\n")
    started = time.monotonic()
    result = subprocess.run([sys.argv[1], str(config), '{"operation":"reserve"}'],
                            capture_output=True, timeout=2)
    assert result.returncode != 0
    assert received.is_set(), result.stderr
    assert time.monotonic() - started >= 0.2
    assert time.monotonic() - started < 1.5
    started = time.monotonic()
    wrapper = ("import os,signal,sys; "
               "signal.signal(signal.SIGALRM,signal.SIG_IGN); "
               "signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGALRM}); "
               "os.execv(sys.argv[1],sys.argv[1:])")
    result = subprocess.run([sys.executable, "-c", wrapper, sys.argv[1], str(config),
                             '{"operation":"reserve"}'],
                            env=dict(os.environ, LD_PRELOAD=sys.argv[2]),
                            capture_output=True, timeout=2)
    assert result.returncode != 0
    assert 0.2 <= time.monotonic() - started < 1.5
