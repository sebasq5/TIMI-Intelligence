"""External process supervisor with incremental byte caps & stripped env (P0.4)."""
from __future__ import annotations

import json
import os
import selectors
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contracts.types import AgentStatus, validate_positive_finite_float

MAX_INPUT_BYTES = 65536     # 64 KiB
MAX_OUTPUT_BYTES = 262144   # 256 KiB
MAX_STDERR_BYTES = 4096     # 4 KiB
DEFAULT_DEADLINE_S = 2.0
LAB_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True, slots=True)
class SupervisorResult:
    status: str
    payload: dict[str, Any]
    wall_ms: float
    timed_out: bool
    output_exceeded: bool
    exit_code: int | None


def _kill_pg(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=1.0)
    except Exception:
        pass


def run_in_supervised_worker(
    request_payload: dict[str, Any],
    deadline_s: float = DEFAULT_DEADLINE_S,
    max_input_bytes: int = MAX_INPUT_BYTES,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> SupervisorResult:
    deadline_s = validate_positive_finite_float(deadline_s, "deadline_s")
    raw_in = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
    if len(raw_in) > max_input_bytes:
        return SupervisorResult(
            status=AgentStatus.RESOURCE_EXHAUSTED.value,
            payload={
                "status": AgentStatus.RESOURCE_EXHAUSTED.value,
                "note": f"Input payload exceeds {max_input_bytes} bytes",
            },
            wall_ms=0.0,
            timed_out=False,
            output_exceeded=False,
            exit_code=None,
        )

    # Strip environment to minimum safe variables (no secrets leaked to worker)
    safe_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(LAB_ROOT),
        "PYTHONIOENCODING": "utf-8",
    }
    cmd = [sys.executable, "-m", "resources.worker_entry"]

    t0 = time.monotonic()
    deadline = t0 + deadline_s
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(LAB_ROOT),
        env=safe_env,
        start_new_session=True,
    )

    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    try:
        proc.stdin.write(raw_in)
        proc.stdin.close()
    except BrokenPipeError:
        pass

    os.set_blocking(proc.stdout.fileno(), False)
    os.set_blocking(proc.stderr.fileno(), False)

    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ, data="out")
    sel.register(proc.stderr, selectors.EVENT_READ, data="err")

    out_buf = bytearray()
    err_buf = bytearray()
    timed_out = False
    output_exceeded = False

    try:
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            events = sel.select(timeout=min(remaining, 0.05))
            if not events and proc.poll() is not None:
                # Drain any final buffered bytes
                break
            for key, _ in events:
                chunk = key.fileobj.read(8192)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                if key.data == "out":
                    if len(out_buf) + len(chunk) > max_output_bytes:
                        output_exceeded = True
                        break
                    out_buf.extend(chunk)
                else:
                    if len(err_buf) < MAX_STDERR_BYTES:
                        err_buf.extend(chunk[: MAX_STDERR_BYTES - len(err_buf)])
            if output_exceeded:
                break
    finally:
        sel.close()

    if timed_out or output_exceeded:
        _kill_pg(proc)
        proc.stdout.close()
        proc.stderr.close()
        wall_ms = (time.monotonic() - t0) * 1000.0
        note = (
            f"Worker killed via SIGKILL after exceeding deadline {deadline_s * 1000:.1f} ms"
            if timed_out
            else f"Worker killed after output exceeded {max_output_bytes} bytes"
        )
        return SupervisorResult(
            status=AgentStatus.RESOURCE_EXHAUSTED.value,
            payload={"status": AgentStatus.RESOURCE_EXHAUSTED.value, "note": note},
            wall_ms=wall_ms,
            timed_out=timed_out,
            output_exceeded=output_exceeded,
            exit_code=proc.returncode,
        )

    remaining = max(0.01, deadline - time.monotonic())
    try:
        proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        _kill_pg(proc)
        proc.stdout.close()
        proc.stderr.close()
        wall_ms = (time.monotonic() - t0) * 1000.0
        return SupervisorResult(
            status=AgentStatus.RESOURCE_EXHAUSTED.value,
            payload={
                "status": AgentStatus.RESOURCE_EXHAUSTED.value,
                "note": f"Worker killed via SIGKILL after exceeding deadline {deadline_s * 1000:.1f} ms",
            },
            wall_ms=wall_ms,
            timed_out=True,
            output_exceeded=False,
            exit_code=proc.returncode,
        )

    proc.stdout.close()
    proc.stderr.close()
    wall_ms = (time.monotonic() - t0) * 1000.0

    if proc.returncode != 0:
        return SupervisorResult(
            status=AgentStatus.VERIFICATION_FAILED.value,
            payload={
                "status": AgentStatus.VERIFICATION_FAILED.value,
                "note": "Worker terminated abnormally (internal details withheld).",
            },
            wall_ms=wall_ms,
            timed_out=False,
            output_exceeded=False,
            exit_code=proc.returncode,
        )

    parsed = json.loads(out_buf.decode("utf-8"))
    return SupervisorResult(
        status=str(parsed.get("status", "UNKNOWN")),
        payload=parsed,
        wall_ms=wall_ms,
        timed_out=False,
        output_exceeded=False,
        exit_code=proc.returncode,
    )
