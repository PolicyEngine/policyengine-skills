#!/usr/bin/env python3
"""Run a review subprocess with a deadline and preserve its stdout for capture.

Timeout and cancellation stop the subprocess group. On Linux they also stop
descendants that moved to another process group or session.
"""

from __future__ import annotations

import argparse
from contextlib import suppress
import ctypes
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def become_child_subreaper() -> None:
    # Linux reparents orphaned descendants to the nearest subreaper.
    pr_set_child_subreaper = 36
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    if prctl(pr_set_child_subreaper, 1, 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, f"cannot enable child adoption: {os.strerror(error)}")


def stop_process_tree(process: subprocess.Popen) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    if sys.platform != "linux":
        return

    parent_pid = str(os.getpid()).encode()
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid:
            continue

        # Killing adopted children can make another generation eligible for
        # adoption. Rescan until waitpid reports that no children remain.
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = stat.read_bytes().rsplit(b") ", 1)[1].split()
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            if fields[1] == parent_pid:
                pid = int(stat.parent.name)
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not math.isfinite(args.seconds) or args.seconds <= 0 or not command:
        parser.error("a positive finite deadline and command are required")

    interruption = None

    def record_interruption(signum, _frame):
        nonlocal interruption
        if interruption is None:
            interruption = signum

    # Record signals even during Popen, so cleanup never interrupts the spawn
    # before we have the process handle.
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, record_interruption)

    started = time.monotonic()
    label = os.path.basename(command[0])
    try:
        if sys.platform == "linux":
            become_child_subreaper()
        process = subprocess.Popen(command, start_new_session=True)
    except OSError as error:
        print(f"Cannot start {label}: {error}", file=sys.stderr)
        print(f"{label}: exit status 127", file=sys.stderr)
        return 127
    deadline = started + args.seconds
    status = None
    while interruption is None:
        # Short waits respond to cancellation and stay within platform limits.
        remaining = max(0, deadline - time.monotonic())
        try:
            status = process.wait(timeout=min(remaining, 0.25))
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                break

    cancelled_by = interruption
    if status is None or cancelled_by is not None:
        stop_process_tree(process)
        cancelled_by = interruption

    # The child's last stderr fragment may not end in a newline.
    print(file=sys.stderr)
    if cancelled_by is not None:
        status = -cancelled_by
    elif status is None:
        print(f"{label}: timed out after {args.seconds:g}s", file=sys.stderr)
        status = 124
    print(f"{label}: elapsed {time.monotonic() - started:.2f}s", file=sys.stderr)
    exit_status = status if status >= 0 else 128 - status
    print(f"{label}: exit status {exit_status}", file=sys.stderr, flush=True)
    if cancelled_by is not None:
        signal.signal(cancelled_by, signal.SIG_DFL)
        signal.raise_signal(cancelled_by)
    return exit_status


if __name__ == "__main__":
    raise SystemExit(main())
