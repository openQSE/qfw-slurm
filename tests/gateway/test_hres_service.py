import asyncio
import configparser
import json
import subprocess
from types import SimpleNamespace

from qfw_slurm_gateway.hres_metadata import HresMetadata
from qfw_slurm_gateway.hres_service import HresService
from qfw_slurm_gateway.journal import Journal
from qfw_slurm_gateway.protocol import (AdmissionDecision, HresRequest, ServiceResult,
                                       GetReservationsRequest, GetReservationsResponse,
                                       ErrorResponse)


def setup(tmp_path, second=AdmissionDecision.ACCEPTED):
    args = {"qpus": "a+b", "workload": "quantum", "circuits": "1",
            "qubits": "2", "depth": "1", "shots": "10"}
    params = ",".join(f"{key}={value}" for key, value in args.items())
    record = {"job_id": 7, "user_id": 1000, "group_id": 1000,
              "sluid": "run-a", "job_state": "PENDING", "time_limit": 5,
              "licenses": f"qpu_a:1[{params}];qpu_b:1[{params}]"}
    cache = HresMetadata(runner=lambda *a, **kw: subprocess.CompletedProcess(
        [], 0, json.dumps({"jobs": [record]}), ""))
    cache.refresh()
    mapping = configparser.ConfigParser()
    mapping.read_string('[resource "a"]\nservice_id=a\n[resource "b"]\nservice_id=b\n')

    class Adapter:
        def __init__(self):
            self.calls = []

        def resolve(self, service):
            return SimpleNamespace(service_id=service, runtime_id="runtime", generation=1)

        def reserve(self, binding, request, job):
            self.calls.append(("reserve", binding.service_id))
            decision = second if binding.service_id == "b" else AdmissionDecision.ACCEPTED
            return ServiceResult(binding.service_id, decision, 0,
                                 reservation_id=11 if decision == AdmissionDecision.ACCEPTED else None)

        def release(self, binding, reservation_id, reason):
            self.calls.append(("release", binding.service_id))
            return {"status": "accepted"}

    journal = Journal(tmp_path / "journal.db")
    adapter = Adapter()
    service = HresService(journal, cache, adapter, "cluster", frozenset({99}), mapping)
    doc = {"operation": "reserve", "job_id": 7, "uid": 1000,
           "sluid": "run-a", "args": args}
    return service, adapter, doc


def test_accept_all_hres_callbacks_share_one_set_and_release_is_idempotent(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        service.controllers = frozenset({99, 100})
        first = await service.handle(HresRequest(101, doc), 99)
        second = await service.handle(HresRequest(102, doc), 99)
        assert first.result == second.result == "0\n101"
        assert adapter.calls == [("reserve", "a"), ("reserve", "b")]
        release = dict(doc, operation="release", payload="101")
        assert (await service.handle(HresRequest(103, release), 100)).result == "0\nreleased"
        assert service.journal.allocation_status("cluster", 7)["hres_attempts"][0]["state"] == "released"
        assert (await service.handle(HresRequest(104, release), 99)).result == "0\nreleased"
        assert adapter.calls.count(("release", "a")) == 1
        assert adapter.calls.count(("release", "b")) == 1
    asyncio.run(run())


def test_delay_rolls_back_before_slurm_retry(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path, AdmissionDecision.DELAYED)
        result = await service.handle(HresRequest(101, doc), 99)
        assert result.result.startswith("10\n")
        assert adapter.calls == [("reserve", "a"), ("reserve", "b"), ("release", "a")]
        result = await service.handle(HresRequest(102, doc), 99)
        assert result.result.startswith("10\n")
    asyncio.run(run())


def test_untrusted_sender_cannot_reserve(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        assert (await service.handle(HresRequest(101, doc), 1000)).result.startswith("20\n")
        assert adapter.calls == []
    asyncio.run(run())


def test_missing_metadata_defers_before_contacting_qpm(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        doc["sluid"] = "new-run"
        assert (await service.handle(HresRequest(101, doc), 99)).result.startswith("10\n")
        assert adapter.calls == []
    asyncio.run(run())


def test_pending_cleanup_is_visible_and_can_retry_known_set(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path, AdmissionDecision.DELAYED)
        adapter.release = lambda *args: {"status": "pending"}
        assert (await service.handle(HresRequest(101, doc), 99)).result.startswith("20\n")
        status = service.journal.allocation_status("cluster", 7)["hres_attempts"][0]
        assert status["state"] == "release-pending"
        assert status["scope"] == "cluster:7:run-a"
        assert service.journal.nonterminal_allocations()[0]["attempt"] == "101"
        adapter.release = lambda *args: {"status": "released"}
        assert (await service.retry_release(status["scope"], 101))["state"] == "released"
        assert service.journal.nonterminal_allocations() == []
    asyncio.run(run())


def test_uncertain_reserve_stays_unresolved_after_known_ids_release(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        original = adapter.reserve
        def reserve(binding, *args):
            if binding.service_id == "b":
                raise TimeoutError("lost response")
            return original(binding, *args)
        adapter.reserve = reserve
        assert (await service.handle(HresRequest(101, doc), 99)).result.startswith("20\n")
        result = await service.retry_release("cluster:7:run-a", 101)
        assert result["state"] == "uncertain"
        assert (await service.handle(HresRequest(102, doc), 99)).result.startswith("20\n")
    asyncio.run(run())


def test_lookup_verifies_owner_membership_and_current_execution(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        assert (await service.handle(HresRequest(101, doc), 99)).result == "0\n101"
        leader = dict(service.metadata.records()[0], het_job_id=7, job_state="RUNNING")
        member = dict(leader, job_id=8, sluid="component", licenses="")
        service.metadata.records = lambda: [leader, member]
        request = GetReservationsRequest(200, "cluster", 8, 1000, 1000)
        reply = await service.lookup(request, 1000)
        assert isinstance(reply, GetReservationsResponse)
        assert reply.canonical_job_id == 7 and len(reply.reservations) == 2
        assert isinstance(await service.lookup(request, 1001), ErrorResponse)
        leader["sluid"] = "requeued"
        assert isinstance(await service.lookup(request, 1000), ErrorResponse)
    asyncio.run(run())


def test_launch_lookup_waits_for_running_snapshot(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        await service.handle(HresRequest(101, doc), 99)
        record = service.metadata.records()[0]
        calls = []
        def records():
            calls.append(True)
            return [dict(record, job_state="RUNNING" if len(calls) > 1 else "PENDING")]
        service.metadata.records = records
        reply = await service.lookup(GetReservationsRequest(201, "cluster", 7, 1000, 1000), 99)
        assert isinstance(reply, GetReservationsResponse) and len(calls) == 2
    asyncio.run(run())


def test_unavailable_qpm_before_reserve_is_a_confirmed_delay(tmp_path):
    async def run():
        service, adapter, doc = setup(tmp_path)
        def unavailable(service):
            raise ConnectionError("not ready")
        adapter.resolve = unavailable
        assert (await service.handle(HresRequest(101, doc), 99)).result.startswith("10\n")
        assert adapter.calls == []
        assert service.journal.hres_operations("cluster:7:run-a") == []
    asyncio.run(run())
