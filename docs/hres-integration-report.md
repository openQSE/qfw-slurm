# HRES integration implementation report

Status: all 12 phases implemented, tested and reviewed. Phase commits are
recorded in both delivery repositories; the branches remain available for
operator evaluation.

## Delivered behavior

HRES is the primary quantum integration. The burst-buffer implementation,
configuration, installation targets and obsolete evaluate protocol are removed.
The nine SPANK metadata options remain available; direct HRES submission is
also supported. Per-QPU MODE_1 resources share a complete workload and one
journaled, execution-scoped admission attempt.

Admission runs synchronously after tentative classical selection. Classical
waiting creates no QPM reservation. Confirmed quantum delay rolls back known
accepts, returns HRES remote failure and permits automatic scheduling retry.
Permanent rejection holds the job; uncertainty remains visible for operator
inspection. Revoke and epilog release the exact known reservation set.
Application steps receive accepted IDs through `QFW_RESERVATIONS`, including
both heterogeneous components and requeued executions with a new SLUID.

MUNGE authenticates the submitting/application user and controller requests.
The gateway matches authoritative background job snapshots and protected site
mappings, propagates the job owner, and retains current QPM credential selection
and API-key binding. Fake-IQM execution verifies redacted credential-binding
metadata while the reservation is active; provider secrets stay out of HRES
payloads and application output. These checks do not claim new authenticated
owner enforcement inside QPMd; that existing gap remains a future TODO.

## Repositories and immutable build inputs

Both delivery branches are named `hres-integration`. Only qfw-slurm and
QFw-SLURM-Cluster implementation/deployment files changed. Slurm, QFw,
qhw-admission and DEFw source were not modified. Existing unrelated operator
files were preserved.

| Input | Revision or image |
| --- | --- |
| qfw-slurm executable source | `b03c5286ac4844a8279e34964d00e4f47cd53230` |
| QFw-SLURM-Cluster phase 12 | `2fc317d989c5aab96ffe84f4a25fc39be4f768fd` |
| Slurm | `9879f0600a48dcdee2a56ee326f631ca6f72fba6` |
| QFw | `04dcc73ed894e66b47bf1acf33ab21fd2a4d5e4d` |
| qhw-admission | `ab80d45d003beace53d09a673feaeb8f9633cb38` |
| DEFw | `87b8090cd30b4dfda2a7f7b149bf30b716f30774` |
| qhw-scheduler | `51d6161ffaf197ad1a05a317bde6f228b1bfdcad` |
| Final evaluation image | `qfw-slurm-hres:final` |
| Final image ID | `sha256:0d660917228b258616a14dfe05e04d0562f590b07ad24b1e4a1a9b4657f9ddb4` |
| Dependency image | `sha256:c5bddd3b02a99b7e942c1a1e360f1e28c8432b86c8147cb1de646b6e44075759` |

Slurm reports `26.11.0-0rc1`; `hres_lua.so` is installed. The local-source
`Dockerfile.hres-integration` rebuilt Slurm, qfw-slurm and current QFw with its
pinned submodules. Simulator binaries and Python dependencies came from the
listed dependency image. The production network-fetch Dockerfile was updated;
the image actually built and tested was the local-source evaluation image.
Subsequent checklist/report commits change documentation only in qfw-slurm.

## Final verification

The isolated `qfw-hres-eval` Compose project uses a controller and two compute
nodes. All final container acceptance suites use the image identified above.

| Check | Result | Coverage |
| --- | --- | --- |
| Container CTest | 11 passed, 9.38 seconds | Lua, Python, native framing/interop, MUNGE, helper faults, install tree |
| Deterministic live scheduler | 12 passed, 47.87 seconds | Accept, waits, hold, rollback, direct/repeated steps, heterogeneous placement, lookup-denial cleanup |
| Actual-provider lifecycle | 16 passed, 350.95 seconds | NWQSim and credential-backed fake IQM |
| Unmodified QFw example programs | 4 passed, 85.27 seconds | Qiskit on both backends; fake-IQM startup/admission stress |
| Cluster startup configuration | Passed | `test_startup_slurm_files.sh` |
| Cluster service lifecycle | Passed | `test_qfw_site_services.sh` |
| Cluster dependency installation fixture | Passed | `test_qfw_build_dependencies.sh`; pinned/fallback/unpinned, Pulser, missing files, paths with spaces |
| Host gateway/inspection aggregate | 101 passed, 1 skipped | Host lacks native interop setup; container native interop passes |
| Script syntax and patch whitespace | Passed | `bash -n`, Python compilation, `git diff --check` |

The obsolete dependency-install test fixture was updated to the current
libquantum monorepo/wheel layout before reporting its successful result.

Real-provider coverage includes accepted IDs and exact release, occupied
classical nodes with no admission attempt, exhausted quantum credits with
`CPUAlloc=0` and HRES `Used=0`, automatic retry, permanent rejection, invalid
classical requirements, requeue with distinct execution/reservation IDs,
multi-QPM rollback, direct submission, repeated steps, both heterogeneous
placements and pending-job edit policy. A tentative node name in a pending job
does not establish an allocation; tests inspect actual CPU and HRES accounting.

The Qiskit NWQSim example checks 1024 Bell-state shots and its statevector;
fake IQM checks deterministic `00:1024`. Both use HRES-owned reservation IDs
and verify provider/journal release after epilog. The unchanged fake-IQM stress
program creates its own diagnostic reservations and requires none active at
scenario cleanup, so its startup/admission sets run as classical jobs inside
the HRES cluster. The separate Qiskit case verifies fake-IQM HRES execution.

The existing shim smoke requires provider `shim` and a hardware QPM. The
configured NWQSim service is a simulator and cannot satisfy that selector.
This conditional checklist item was reviewed as not applicable and is not
counted as a passing shim execution. No QFw changes were added for it.

## Findings and operational requirements

- Stock MODE_1 selects a sufficient layer. Each named QPU therefore has its
  own resource with a single layer; all requested resources share one complete
  admission set. Stock Slurm allows licenses only on heterogeneous component
  zero; applications on either component retrieve the common accepted set.
- Configure periodic main scheduling. Evaluation uses `sched_interval=2`
  together with two-second backfill; supplied production configuration uses
  five seconds. Backfill alone may skip an unchanged queue and delay retry
  after external capacity becomes free.
- Quantum workload, walltime, account and QOS edits require resubmission.
  This keeps admission inputs stable across background snapshot publication;
  unrelated comment edits remain supported and are tested.
- Context lookup briefly waits for the RUNNING snapshot to become visible.
  Failed SPANK initialization uses `ESPANK_JOB_FAILURE`, releasing the job's
  reservation without draining a node. Lookup-denial coverage verifies this.
- Gateway requests have a 2.5-second budget inside the native helper's
  three-second absolute deadline. The helper also bounds stalled local MUNGE
  authentication, DNS and socket work with a process watchdog. Fault tests
  verify a 250 ms budget, including inherited ignored/blocked SIGALRM.
- An earlier logging-enabled real-provider run measured 43 HRES responses
  with median 81.84 ms and maximum 2388.87 ms, including cold service binding.
  This is observed evaluation latency, not a production guarantee; production
  deadlines require site measurement because Slurm holds its job lock.
- Evaluation credentials are synthetic and belong to root in the isolated
  cluster. Unit tests separately cover user/controller authorization. No
  external provider credentials or physical quantum hardware were exercised.

The three preexisting QFw shortcomings remain unchanged and are described in
[hres-integration-todo.md](hres-integration-todo.md): reserve deduplication and
definitive lost-response recovery, authenticated caller-to-owner enforcement,
and autonomous expiration cleanup. Unknown reservation outcomes remain held
for inspection; known IDs can be cleaned up with exact SLUID/attempt tools.

## Reproduction and phase history

Follow the cluster recipe
[`test-hres-integration.md`](../../QFw-SLURM-Cluster/docs/recipes/test-hres-integration.md)
for local build contexts, protected configuration, Compose startup, CTest,
deterministic scheduler tests and `bash test_scripts/hres/run_providers.sh`.
The latter runs the actual-provider matrix followed by the example suite.
Final raw logs for this session are `/tmp/hres-final-image-build-clean.log`,
`/tmp/hres-final-ctest.log`, `/tmp/hres-final-lifecycle.log`, and
`/tmp/hres-final-providers-and-examples.log`. These are session evidence;
committed tests and the recipe provide reproducible validation.

Each phase's test/review item and completion evidence are tracked in
[hres-integration-implementation.md](hres-integration-implementation.md).
The principal qfw-slurm phase commits are `2d2f212` (1), `a6f6963` (2),
`165ec71` (3), `cb8d1d0` (4), `56baa51` (5), `112ebe7` (6), `d8411dd` (7),
`9b86ed5` (8), `ed6a285` (9), `fe9fd28` (10), and `cb94345` (11).
Cluster phase commits are `227acfd` (7), `8027fff` (8), `9e7f5ca` (10),
`213559c` (11), and `2fc317d` (12). Focused follow-up commits record issues found in integrated tests. The final qfw-slurm documentation
commit records phase 12 acceptance without changing the tested executable.
