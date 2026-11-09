import json
import subprocess
import threading

import pytest

from qfw_slurm_gateway.hres_metadata import HresMetadata, MetadataUnavailable
from qfw_slurm_gateway.slurm_verifier import SlurmVerificationError


def test_callback_uses_snapshot_without_controller_rpc():
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps({"jobs": [
            {"job_id": 7, "user_id": 1000, "step_id": {"sluid": "run-a"}, "time_limit": 5},
        ]}), "")

    cache = HresMetadata(runner=runner)
    with pytest.raises(MetadataUnavailable):
        cache.get(7, 1000, "run-a")
    cache.refresh()
    assert cache.get(7, 1000, "run-a")["time_limit"] == 5
    assert len(calls) == 1
    with pytest.raises(SlurmVerificationError):
        cache.get(7, 1001, "run-a")
    with pytest.raises(MetadataUnavailable):
        cache.get(7, 1000, "run-b")
    assert len(calls) == 1


def test_stale_snapshot_defers_admission():
    now = [1.0]
    result = subprocess.CompletedProcess([], 0, json.dumps({"jobs": [
        {"job_id": 7, "user_id": 1000, "sluid": "run-a"},
    ]}), "")
    cache = HresMetadata(runner=lambda *a, **kw: result, clock=lambda: now[0])
    cache.refresh()
    now[0] = 7.0
    with pytest.raises(MetadataUnavailable):
        cache.get(7, 1000, "run-a")


def test_blocked_refresh_does_not_block_callback_reads():
    entered = threading.Event()
    finish = threading.Event()

    def runner(*args, **kwargs):
        entered.set()
        assert finish.wait(2)
        return subprocess.CompletedProcess([], 0, '{"jobs": []}', "")

    cache = HresMetadata(runner=runner)
    thread = threading.Thread(target=cache.refresh)
    thread.start()
    try:
        assert entered.wait(1)
        with pytest.raises(MetadataUnavailable):
            cache.get(7, 1000, "run-a")
    finally:
        finish.set()
        thread.join(2)
    assert not thread.is_alive()
