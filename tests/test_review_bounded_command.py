"""Run actual subprocesses to protect deadline and exit-status propagation."""

from contextlib import suppress
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time

import pytest


SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills/review-program/scripts/run_bounded.py"
)


def test_preserves_captured_stdout_and_failure_status():
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--seconds",
            "5",
            sys.executable,
            "-c",
            "print('captured-sha'); raise SystemExit(7)",
        ],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 7
    assert result.stdout == "captured-sha\n"
    assert "exit status 7" in result.stderr


def test_timeout_kills_descendants_and_closes_inherited_pipes():
    started = time.monotonic()
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--seconds",
            "0.2",
            sys.executable,
            "-c",
            "import subprocess,sys,time; "
            "subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)']); "
            "time.sleep(30)",
        ],
        text=True,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 124
    assert "timed out" in result.stderr
    assert "exit status 124" in result.stderr
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("seconds", ["nan", "inf", "1e400"])
def test_rejects_non_finite_deadline_before_starting_command(seconds):
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--seconds",
            seconds,
            sys.executable,
            "-c",
            "print('started')",
        ],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert "positive finite deadline" in result.stderr


@pytest.mark.parametrize("name", ["child", "-child"])
def test_strips_only_the_leading_separator(tmp_path, monkeypatch, name):
    (tmp_path / name).symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--seconds",
            "5",
            "--",
            name,
            "-c",
            "import sys; print(*sys.argv[1:])",
            "--seconds",
            "child-value",
            "--",
        ],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "--seconds child-value --\n"


def test_separator_without_command_is_a_usage_error():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--"],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "command are required" in result.stderr


def test_diagnostics_start_on_a_new_line_after_child_stderr():
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            sys.executable,
            "-c",
            "import os; os.write(1, bytes(range(256))); "
            "os.write(2, b'child line\\nfragment')",
        ],
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0
    assert result.stdout == bytes(range(256))
    line, fragment, elapsed, status = result.stderr.splitlines()
    label = os.fsencode(Path(sys.executable).name)
    assert (line, fragment) == (b"child line", b"fragment")
    assert elapsed.startswith(label + b": elapsed ")
    assert status == label + b": exit status 0"


def assert_stops_tree(setup, seconds, expected_status, interruption=None):
    child_code = (
        "import os, signal\n"
        "if os.fork() == 0:\n"
        f"    {setup}\n"
        "    print(os.getppid(), os.getpid(), flush=True)\n"
        "signal.pause()\n"
    )
    with tempfile.TemporaryFile() as stderr, subprocess.Popen(
        [
            sys.executable,
            str(SCRIPT),
            "--seconds",
            seconds,
            sys.executable,
            "-c",
            child_code,
        ],
        stdout=subprocess.PIPE,
        stderr=stderr,
    ) as wrapper:
        pids = []
        try:
            assert select.select([wrapper.stdout], [], [], 15)[0], "tree did not start"
            pids = [int(pid) for pid in wrapper.stdout.readline().split()]
            assert len(pids) == 2, "tree exited before becoming ready"
            if interruption is not None:
                wrapper.send_signal(interruption)
            assert wrapper.wait(timeout=15) == expected_status
            assert select.select([wrapper.stdout], [], [], 2)[0], "tree still running"
            assert wrapper.stdout.read(1) == b""
            stderr.seek(0)
            return stderr.read().decode()
        except BaseException:
            for pid in pids:
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            if wrapper.poll() is None:
                wrapper.kill()
            raise


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux child adoption")
@pytest.mark.parametrize("setup", ["os.setsid()", "os.setpgid(0, 0)"])
def test_timeout_kills_descendants_outside_the_original_process_group(setup):
    stderr = assert_stops_tree(setup, "5", 124)
    assert "timed out after 5s" in stderr
    assert "exit status 124" in stderr


@pytest.mark.parametrize("interruption", [signal.SIGTERM, signal.SIGINT])
def test_interrupting_wrapper_kills_process_group(interruption):
    stderr = assert_stops_tree("pass", "60", -interruption, interruption)
    assert f"exit status {128 + interruption}" in stderr
    assert "Traceback" not in stderr
