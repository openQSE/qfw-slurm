# HRES integration implementation report

Status: implementation in progress. Unchecked phases in the implementation
checklist remain outstanding; this report is not a completion claim.

## Baseline

Both repositories are on `hres-integration`. qfw-slurm starts at `e940e0a6`.
QFw is `04dcc73`; the inspected Slurm checkout is `9879f060`. Existing untracked
operator files in the cluster checkout are preserved.

The cluster currently selects Slurm `slurm-25-05-0-1`; its Dockerfile asserts
the burst-buffer plugin. Its build/deployment still needs conversion to the
existing HRES-capable Slurm interface. No running Docker containers were present
at the start. Existing cluster images are available for build/test tooling.

## Phase 1 review

Branch names and worktrees were inspected. Current source, installation targets,
driver, protocol, job-submit hook, gateway verifier and journal were inspected.
The existing metadata verifier performs synchronous controller queries, so it
cannot be used unchanged by HRES pre-run.

## Phase 2 review

Added a background metadata snapshot reader with nonblocking callback reads,
UID/SLUID matching, age checks and complete snapshot replacement. Its RPC runs
outside the cache lock. Slurm JOB_INFO nests SLUID under `step_id`; refresh
normalizes that field. Lifecycle handling consumes this reader rather than
issuing a callback RPC. Missing/mismatched metadata returns temporary failure.

| Field | Current authoritative source |
| --- | --- |
| Job ID, UID, execution SLUID | HRES callback matched against cached JOB_INFO |
| Group, account, QOS, priority, effective time limit | JOB_INFO background snapshot |
| Username | NSS lookup of the snapshot UID |
| Heterogeneous membership | JOB_INFO het_job_id and component owner fields |
| Workload and named QPUs | Callback arguments compared with JOB_INFO licenses |
| Site resource/service identities | Protected native plugin configuration |

Live Slurm job 1 deferred on its first scheduling pass until its snapshot was
published. Its next pass reserved, ran `printenv QFW_RESERVATIONS`, printed
`[["nwqsim","1"]]`, and released at epilog. The admission backend in this
initial scheduler check was the explicitly labeled deterministic fixture.
Real NWQSim and fake-IQM execution remain separate phase 12 requirements.

## Verification

Commands and results are recorded below as they complete.

- Baseline: `cmake -S . -B build-hres -DQFW_SLURM_BUILD_TESTS=ON`,
  `cmake --build build-hres -j4`, and CTest: eight passed, one MUNGE system
  test skipped because the host daemon was absent. Lua was unavailable on the
  host; its tests are run in the container rather than counted as host passes.
- Background metadata reader: three focused tests passed, including a blocked
  controller refresh concurrent with a callback read.
- Existing cluster image provides Lua 5.4, MUNGE and QFw dependencies. A separate
  temporary toolbox container is compiling the existing Slurm source out of
  tree; the Slurm repository remains unmodified.
- Current container aggregate CTest: 10/10 passed, including Lua, native
  gateway-client exchange, Python/native interop, MUNGE driver/gateway system
  tests and install-tree smoke. Existing Slurm compiled and installed as
  `26.11.0-0rc1` with `hres_lua.so`.

## Resource model correction

Source inspection found `hres_job_resolve()` rebuilds MODE_1 charges by
choosing one sufficient layer. Separate `qpu_<name>` HRES resources are used
for exact named QPUs, each with a single eligible-node layer. Every resource's
callback participates in one full-set gateway reservation, receiving the same
known attempt payload. This preserves the user-facing selection and multi-QPU
accounting without modifying Slurm.

## Phase 7 review

The stock controller rejects licenses on non-leader heterogeneous components
(`proc_req.c`, REQUEST_SUBMIT_BATCH_HET_JOB). The submission hook translates
SPANK metadata on component zero only. Application placement remains available
on either group. Live job 14 started group zero on hres-node, then group one on
hres-node2; both printed `[["nwqsim","17"]]`. A ten-case scheduler suite passed,
including group waits and release after a group-one application failure. The
latter tests task-failure cleanup, not an artificially forced select_nodes
failure between component commits.

## Phase 10 review

QFw-SLURM-Cluster now builds the HRES branch, selects Slurm `9879f060` and QFw
`04dcc73`, generates resource YAML/Lua from the native mapping, and installs
matching scripts/helper paths. The production gateway deadline is 2.5 seconds
inside the native 3-second deadline. The native mapping contains no secrets
and is root-owned/readable by the gateway service.

The isolated evaluation build uses current local sources. Image
`sha256:ced3c8439a0fe5a57d53d7ba79b24b8649a3eb5d67070d5cf912a874d5f36643`
contains qfw-slurm `ed6a285` and QFw `04dcc73`. Admission is `ab80d45`; DEFw
is `87b8090`. The dependency image is
`sha256:c5bddd3b02a99b7e942c1a1e360f1e28c8432b86c8147cb1de646b6e44075759`.
NWQSim binaries and Python dependencies are reused from that immutable image;
Slurm and QFw/admission/scheduler/DEFw are rebuilt. Installed module imports and
`hres_lua.so` were checked. Slurm reports `26.11.0-0rc1`.

All 11 CTest targets and all 11 live scheduler contract tests passed in the
fresh image. Cluster `test_startup_slurm_files.sh`,
`test_qfw_build_dependencies.sh` and `test_qfw_site_services.sh` pass. The
production network-fetch Dockerfile was updated; the image actually built and
run is the local-source evaluation Dockerfile, which tests the unpushed branch.

## Phase 11 review

Current QFw starts NWQSim with PRTE and fake IQM with `credential-mode: required`.
The fake service uses a synthetic, root-owned file credential for the verified
job owner. No QFw, admission or DEFw repository changes are needed. Fifteen
actual-provider lifecycle cases pass (ten matrix cases plus five requeue,
multi-QPM and application-context cases). The deterministic suite separately
passes its lookup-denial fault test: `ESPANK_JOB_FAILURE` fails the job and
releases its QPM reservation without draining the compute node.

| Scenario | NWQSim job | Fake-IQM job | Observation |
| --- | --- | --- | --- |
| Accepted context | 18 | 19 | Accepted IDs delivered; provider and journal show released |
| Classical wait | 21 | 23 | No HRES attempt while the node was occupied; automatic start after release |
| Quantum wait | 24 | 25 | Credit exhaustion gives confirmed rollback, CPUAlloc=0 and HRES Used=0; automatic retry succeeds |
| Permanent rejection | 26 | 27 | Credit request exceeds policy limit; held with no allocation |
| Requeue | 37 | 38 | New SLUID and reservation ID; both execution sets released |
| Multi-QPM rollback | 39 | 39 | Fake IQM accepts first, NWQSim delays; fake reservation released before retry |
| Direct HRES/repeated steps | — | 40 | Identical accepted set across steps |
| Heterogeneous placement | 41 | — | Both components receive the common accepted context |

Unknown-node classical submissions are rejected before admission. The test
uses an invalid node name because Slurm can accept an impossible node count
as a pending job under its configured partition-limit policy. Requeue tests
wait for actual application startup and bypass Slurm's two-minute requeue
backoff with an explicit test-only StartTime update.

A logging-enabled sample of 43 HRES responses measured 0.35–2388.87 ms, median
81.84 ms. The largest response included cold service binding; the controller
log recorded that lock delay. These are observed test timings, not a guarantee
for a production workload. The gateway deadline is 2.5 seconds inside the
helper's 3-second deadline. A separate stalled-transport test verifies a
250 ms helper deadline.

Final metadata review made quantum walltime/account/QOS edits require
resubmission, alongside workload edits. Current HRES callbacks cannot identify
a change to those fields between snapshot refresh and admission. The
modification hook enforces their immutability and permits unrelated comments;
Lua tests and a live held-job modification check pass.
