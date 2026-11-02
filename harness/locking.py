"""Exclusive, non-blocking locks that serialize spending invocations.

Atomic JSON replacement protects a ledger from torn writes but not from two
processes spending the same allowance. Every batch directory and every plan
state directory is guarded by an OS advisory lock held for the whole run
(``fcntl.flock`` on POSIX, ``msvcrt.locking`` on Windows). A second
invocation on the same batch or plan refuses immediately with ``LockHeld``;
it never waits and never proceeds. The lock is released by the OS if the
process dies, so a crash cannot leave a stale lock that blocks recovery.
"""
import contextlib
import json
import os
import socket
import time
from pathlib import Path


class LockHeld(RuntimeError):
    """Another live process holds this lock; the caller must not proceed."""


@contextlib.contextmanager
def exclusive_lock(directory, name=".openagentbench.lock"):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    handle = open(path, "a+b")
    try:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LockHeld(f"another process is running in {directory}; refusing to start a second one") from None
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "host": socket.gethostname(),
                                 "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}).encode())
        handle.flush()
        yield path
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
