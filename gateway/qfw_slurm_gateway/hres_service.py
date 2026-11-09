"""Synchronous-HRES request handling using current Slurm and QPM APIs."""

from __future__ import annotations

import asyncio
import configparser
import dataclasses
import hashlib
import json
import logging
import re
from weakref import WeakValueDictionary

from .hres_metadata import MetadataUnavailable
from .protocol import (
    AdmissionDecision, HresResponse, ReserveRequest, Workload, WorkloadKind,
    ErrorResponse, GatewayError, GetReservationsResponse, Reservation,
)
from .slurm_verifier import SlurmVerificationError, SlurmVerifier, _number

LOG = logging.getLogger(__name__)


class HresService:
    def __init__(self, journal, metadata, adapter, cluster, controllers, mapping):
        self.journal = journal
        self.metadata = metadata
        self.adapter = adapter
        self.cluster = cluster
        self.controllers = controllers
        self.mapping = mapping
        self._locks = WeakValueDictionary()

    async def lookup(self, request, sender):
        try:
            # Launch can beat the background publication of RUNNING. Lookup
            # runs after pre-run returns, so waiting for that publication
            # cannot create the controller/callback lock cycle.
            for attempt in range(31):
                records = self.metadata.records()
                record = next(item for item in records
                              if _number(item.get("job_id"), "job ID") == request.observed_job_id)
                state = SlurmVerifier._verified_job(record, request.observed_job_id).state
                if state != "PENDING" or attempt == 30:
                    break
                await asyncio.sleep(0.05)
            uid = _number(record.get("user_id"), "UID")
            gid = _number(record.get("group_id"), "GID")
            if SlurmVerifier._verified_job(record, request.observed_job_id).state not in {
                    "RUNNING", "CONFIGURING", "COMPLETING"}:
                raise SlurmVerificationError("lookup requires a current allocation")
            if (request.cluster_name != self.cluster or
                    (request.job_uid, request.job_gid) != (uid, gid) or
                    sender not in self.controllers | {uid}):
                raise SlurmVerificationError("lookup identity differs from Slurm")
            leader = SlurmVerifier._canonical_job_id(record)
            members = [item for item in records
                       if SlurmVerifier._canonical_job_id(item) == leader]
            quantum = any("qpu_" in str(item.get("licenses", "")) for item in members)
            if not quantum:
                return ErrorResponse(GatewayError.ALLOCATION_NOT_FOUND,
                                     request.request_id, "classical-only allocation")
            reservations = {}
            for member in members:
                if _number(member.get("user_id"), "UID") != uid:
                    raise SlurmVerificationError("component owner differs")
                scope = self.scope(self.cluster, _number(member.get("job_id"), "job ID"),
                                   str(member.get("sluid", "")))
                for row in self.journal.hres_operations(scope):
                    value = json.loads(row["response_json"] or "{}")
                    if value.get("state") != "accepted":
                        continue
                    for item in value["reservations"]:
                        if item.get("released") or item["service"] in reservations:
                            raise ValueError("inconsistent accepted reservation set")
                        reservations[item["service"]] = Reservation(item["service"], int(item["id"]))
            if not reservations:
                return ErrorResponse(GatewayError.ALLOCATION_NOT_ACCEPTED,
                                     request.request_id, "HRES reservation context is not accepted")
            return GetReservationsResponse(request.request_id, leader,
                                           tuple(reservations[key] for key in sorted(reservations)))
        except Exception as error:
            return ErrorResponse(GatewayError.UNAUTHORIZED, request.request_id, str(error)[:2048])

    @staticmethod
    def scope(cluster, job_id, sluid):
        return f"{cluster}:{job_id}:{sluid}"

    async def handle(self, request, sender_uid):
        if sender_uid not in self.controllers:
            return HresResponse("20\ncontroller identity required")
        doc = request.document
        try:
            job_id = _number(doc.get("job_id"), "job ID")
            uid = _number(doc.get("uid"), "UID")
            sluid = doc["sluid"]
            if not isinstance(sluid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sluid):
                raise ValueError("invalid execution identity")
            scope = self.scope(self.cluster, job_id, sluid)
            lock = self._locks.setdefault(scope, asyncio.Lock())
            async with lock:
                if doc.get("operation") == "reserve":
                    record = self.metadata.get(job_id, uid, sluid)
                    state = SlurmVerifier._verified_job(record, job_id).state
                    if state not in {"PENDING", "CONFIGURING", "RUNNING"}:
                        raise ValueError("job is not eligible for HRES admission")
                    return await self._reserve(request.request_id, scope, doc, record, sender_uid)
                if doc.get("operation") == "release":
                    return await self._release(scope, doc, sender_uid)
                raise ValueError("unknown HRES operation")
        except MetadataUnavailable as error:
            return HresResponse(f"10\n{error}")
        except Exception as error:
            LOG.exception("HRES operation failed job=%s", doc.get("job_id"))
            return HresResponse(f"20\n{str(error)[:2048]}")

    def _workload(self, doc, record):
        args = doc.get("args")
        if not isinstance(args, dict):
            raise ValueError("missing HRES workload arguments")
        # Match callback arguments against the controller's published request.
        licenses = record.get("licenses") or ""
        if not isinstance(licenses, str):
            raise MetadataUnavailable("license metadata is not ready")
        match = re.search(r"(?:^|[,;])qpu_[A-Za-z0-9_]+(?::[^\[,;]+)?\[([^]]+)\]", licenses)
        if not match:
            raise MetadataUnavailable("quantum request metadata is not ready")
        authoritative = dict(item.split("=", 1) for item in match[1].split(","))
        if args != authoritative:
            raise MetadataUnavailable("quantum request metadata changed")
        minutes = _number(record.get("time_limit"), "time limit")
        if not 0 < minutes < 4294967294:
            raise ValueError("finite Slurm time limit is required")
        names = args["qpus"].split("+")
        if len(set(names)) != len(names) or not names:
            raise ValueError("invalid QPU set")
        services = []
        for name in names:
            resource = "qpu_" + re.sub(r"[^A-Za-z0-9_]", "_", name)
            expected = re.search(r"(?:^|[,;])" + re.escape(resource) + r":1\[([^]]+)\]", licenses)
            if expected is None or dict(item.split("=", 1) for item in expected[1].split(",")) != args:
                raise ValueError("requested QPU set differs from charged HRES resources")
            section = f'resource "{name}"'
            services.append(self.mapping.get(section, "service_id"))
        values = {}
        for key in ("circuits", "qubits", "depth", "shots", "oneq", "twoq", "measurements"):
            if key not in args:
                continue
            value = args[key]
            limit = 2**32 - 1 if key == "qubits" else 2**64 - 1
            if (not isinstance(value, str) or not value.isascii() or
                    not value.isdecimal() or not 0 < int(value) <= limit):
                raise ValueError(f"invalid {key}")
            values[key] = int(value)
        kind = {"quantum": WorkloadKind.QUANTUM, "hybrid": WorkloadKind.HYBRID}[args["workload"]]
        workload = Workload(kind, minutes * 60 * 10**9,
            values["circuits"], values["qubits"], values["depth"], values["shots"],
            values.get("oneq"), values.get("twoq"), values.get("measurements"))
        return workload, tuple(sorted(services))

    async def _reserve(self, request_id, scope, doc, record, sender):
        workload, services = self._workload(doc, record)
        for row in self.journal.hres_operations(scope):
            if row["state"] == "started":
                raise ValueError("prior HRES attempt has an unresolved outcome")
            value = json.loads(row["response_json"] or "{}")
            if value.get("state") == "accepted" and value.get("args") == doc["args"]:
                # Several QPU HRES contexts participate in the same Slurm
                # pre-run. They all receive the same full-set reservation.
                return HresResponse(f"0\n{row['request_id']}")
            if value.get("state") in {"accepted", "release-pending"}:
                raise ValueError("prior HRES attempt still owns reservations")
        job = dataclasses.replace(SlurmVerifier._verified_job(record, doc["job_id"]),
                                  cluster_name=self.cluster)
        request = ReserveRequest(request_id, self.cluster, doc["job_id"],
                                 job.uid, job.gid, workload, services,
                                 execution_id=doc["sluid"])
        # A failed discovery/readiness check precedes every reserve call, so
        # this is a confirmed no-reservation delay, not an unknown admission.
        try:
            bindings = [await asyncio.to_thread(self.adapter.resolve, service)
                        for service in services]
        except Exception as error:
            LOG.warning("HRES readiness deferred job=%s: %s", doc["job_id"], error)
            return HresResponse("10\nQPM readiness is unavailable")
        fingerprint = hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()
        prior = self.journal.begin_operation(sender, "hres", request_id, fingerprint, scope)
        if prior is not None:
            raise ValueError("duplicate HRES transport request")
        result = {"state": "reserving", "uid": job.uid, "scope": scope,
                  "args": doc["args"],
                  "request_id": str(request_id), "reservations": []}
        try:
            for service, binding in zip(services, bindings):
                decision = await asyncio.to_thread(self.adapter.reserve, binding, request, job)
                if decision.decision != AdmissionDecision.ACCEPTED:
                    result["decision"] = decision.decision.name.lower()
                    result["diagnostic"] = decision.diagnostic
                    complete = await self._release_records(result["reservations"])
                    result["state"] = "rolled-back" if complete else "release-pending"
                    self.journal.complete_operation(sender, "hres", request_id, result, scope)
                    if not complete:
                        return HresResponse("20\nQPM rollback is pending")
                    code = 10 if decision.decision == AdmissionDecision.DELAYED else 20
                    LOG.info("HRES decision job=%s decision=%s diagnostic=%s",
                             doc["job_id"], decision.decision, decision.diagnostic)
                    return HresResponse(f"{code}\n{decision.diagnostic or 'QPM admission declined'}")
                result["reservations"].append({
                    "service": service, "id": str(decision.reservation_id),
                    "runtime": binding.runtime_id, "released": False,
                })
                self.journal.complete_operation(sender, "hres", request_id, result, scope, "started")
            result["state"] = "accepted"
            self.journal.complete_operation(sender, "hres", request_id, result, scope)
            return HresResponse(f"0\n{request_id}")
        except Exception:
            await self._release_records(result["reservations"])
            # Preserve uncertainty using the existing journal. QFw request
            # deduplication and definitive lost-response recovery are deferred.
            result["state"] = "uncertain"
            self.journal.complete_operation(sender, "hres", request_id, result, scope, "started")
            raise

    async def retry_release(self, scope, attempt):
        """Operator retry for one explicit, journaled execution/attempt."""
        for row in self.journal.hres_operations(scope):
            if row["request_id"] != str(attempt):
                continue
            result = json.loads(row["response_json"] or "{}")
            if not result.get("reservations"):
                raise ValueError("attempt has no known reservation IDs to release")
            # Releasing known IDs does not resolve a lost reserve response.
            unresolved = row["state"] == "started"
            complete = await self._release_records(result["reservations"])
            result["state"] = "uncertain" if unresolved else (
                "released" if complete else "release-pending")
            self.journal.complete_operation(row["sender_uid"], "hres", attempt,
                                            result, scope,
                                            "started" if unresolved else "complete")
            return result
        raise ValueError("HRES attempt is not in the journal")

    async def _release_records(self, records):
        complete = True
        for item in reversed(records):
            if item.get("released"):
                continue
            try:
                binding = await asyncio.to_thread(self.adapter.resolve, item["service"])
                if binding.runtime_id == item["runtime"]:
                    reply = await asyncio.to_thread(self.adapter.release, binding, int(item["id"]), 0)
                    if reply.get("status") not in {"accepted", "released", "not-found"}:
                        complete = False
                        continue
                item["released"] = True
            except Exception:
                complete = False
        return complete

    async def _release(self, scope, doc, sender):
        target = str(doc.get("payload", ""))
        for row in self.journal.hres_operations(scope):
            if row["request_id"] != target:
                continue
            result = json.loads(row["response_json"] or "{}")
            if result.get("uid") != doc["uid"]:
                raise SlurmVerificationError("release owner differs")
            complete = await self._release_records(result.get("reservations", []))
            result["state"] = "released" if complete else "release-pending"
            self.journal.complete_operation(sender, "hres", int(target), result, scope)
            return HresResponse("0\nreleased" if complete else "20\nrelease pending")
        raise ValueError("HRES release payload is not in the journal")
