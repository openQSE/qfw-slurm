"""Refresh authoritative job metadata outside synchronous HRES callbacks.

The controller holds its job lock during pre-run. A callback must never query
that controller through scontrol, directly or indirectly through the gateway.
This cache publishes complete snapshots and never holds its lock during RPC.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

from .slurm_verifier import SlurmVerificationError, _number


class MetadataUnavailable(SlurmVerificationError):
    """The scheduler can retry after a matching snapshot becomes available."""


@dataclasses.dataclass(frozen=True)
class JobSnapshot:
    record: dict[str, Any]
    captured_at: float


class HresMetadata:
    """Read all jobs on a background thread; callbacks only read memory."""

    def __init__(
        self,
        command: str = "scontrol",
        interval: float = 1.0,
        max_age: float = 5.0,
        timeout: float = 2.0,
        runner: Callable = subprocess.run,
        clock: Callable = time.monotonic,
    ):
        self.command = command
        self.interval = interval
        self.max_age = max_age
        self.timeout = timeout
        self.runner = runner
        self.clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._jobs: dict[int, JobSnapshot] = {}

    def refresh(self) -> None:
        result = self.runner(
            [self.command, "--json", "show", "jobs"],
            check=False, capture_output=True, text=True, timeout=self.timeout,
        )
        if result.returncode:
            raise MetadataUnavailable("job metadata refresh failed")
        jobs = json.loads(result.stdout)["jobs"]
        if not isinstance(jobs, list):
            raise MetadataUnavailable("job metadata response is invalid")
        captured_at = self.clock()
        for record in jobs:
            # JOB_INFO exposes the execution ID inside its step_id object.
            step_id = record.get("step_id")
            if isinstance(step_id, dict):
                record["sluid"] = step_id.get("sluid", "")
        snapshots = {
            _number(record.get("job_id"), "job ID"):
                JobSnapshot(dict(record), captured_at)
            for record in jobs
        }
        with self._lock:
            self._jobs = snapshots

    def get(self, job_id: int, uid: int, sluid: str) -> dict[str, Any]:
        with self._lock:
            snapshot = self._jobs.get(job_id)
        if snapshot is None or self.clock() - snapshot.captured_at > self.max_age:
            raise MetadataUnavailable("matching HRES metadata is not ready")
        record = snapshot.record
        if _number(record.get("user_id"), "UID") != uid:
            raise SlurmVerificationError("HRES job owner differs from Slurm")
        if not sluid or str(record.get("sluid", "")) != sluid:
            raise MetadataUnavailable("HRES execution metadata is not ready")
        # Return a copy: callers cannot change a published snapshot.
        return dict(record)

    def records(self) -> list[dict[str, Any]]:
        now = self.clock()
        with self._lock:
            return [dict(item.record) for item in self._jobs.values()
                    if now - item.captured_at <= self.max_age]

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("metadata refresh is already running")
        self._thread = threading.Thread(
            target=self._run, name="hres-job-metadata", daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh()
            except (OSError, ValueError, KeyError, TypeError,
                    subprocess.TimeoutExpired, SlurmVerificationError):
                # Existing snapshots age out; an RPC failure cannot authorize
                # a reservation from stale or fabricated metadata.
                pass
            self._stop.wait(self.interval)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(self.timeout + self.interval + 1)
            if self._thread.is_alive():
                raise RuntimeError("metadata refresh did not stop")
