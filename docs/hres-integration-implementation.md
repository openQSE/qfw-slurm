# HRES integration implementation checklist

Status: all 12 phases implemented, tested and reviewed; phase evidence is
recorded below and in the implementation report.
The controlling design is [hres-integration.md](hres-integration.md).

## Instructions to the implementation agent

1. Read the design and this checklist at the start of every session. Resume at
   the first unfinished applicable step and follow its dependencies.
2. Read the actual files listed for a step before editing. Resolve source
   differences in the plan using concrete code evidence.
3. After implementing each numbered step, run its focused checks, record the
   commands/results and revisions under that step, and immediately check the
   completed items. Keep partially implemented or failing items unchecked.
4. Record a blocker with the exact file, interface and observed failure. Continue
   independent work and request direction when current APIs cannot satisfy a
   required behavior. Material behavior changes require operator validation.
5. Keep qfw-slurm changes on `hres-integration`. Use `hres-integration` in
   QFw-SLURM-Cluster for build, deployment and cluster test changes. Preserve
   existing work in both repositories.
6. Commit each phase after its tests and review pass. Use a separate commit
   per phase in each affected repository and record the revision.
7. End each session with completed steps, evidence, next work and blockers.
   Present both branches and their test results for operator evaluation.

The implementation uses current Slurm, QFw, qhw-admission and DEFw APIs. The
only repositories changed are qfw-slurm and QFw-SLURM-Cluster. Existing QFw gaps
are documented in [hres-integration-todo.md](hres-integration-todo.md): reserve
deduplication/definitive recovery, authenticated caller-to-owner enforcement,
and autonomous expiration. They remain future work; this checklist adds no
fixes, substitute subsystems or acceptance gates for them.

Each checkbox below represents implementation or verification work for the
HRES migration. Add an evidence entry after each step using:

> State: NOT STARTED. Files/revisions: —. Commands/results: —. Blockers: —.

## Required outcomes

- Classical scheduling waits create no QPM reservation.
- A synchronous HRES pre-run makes one binding admission attempt after
  tentative classical/HRES selection. Confirmed capacity delay returns
  `ESLURM_HRES_REMOTE_FAIL` for automatic scheduling retry.
- Known earlier accepts are released before a multi-QPM delay is classified
  as a confirmed rollback. Known accepted sets are released on revoke/epilog.
- Permanent rejection produces a Slurm hold and a detailed qfw-slurm diagnostic.
  Uncertain outcomes retain current unresolved-state/operator behavior.
- Existing SPANK metadata, MUNGE verification, user credential selection,
  provider API-key binding and application reservation context remain usable.
- HRES replaces the burst-buffer integration completely.
- A fresh cluster runs tests and end-to-end QFw examples against NWQSim and
  fake IQM using current repository APIs and recorded build revisions.

## Source baseline and delivery dependencies

Inspected revisions: qfw-slurm `e940e0a6`, Slurm `9879f060`,
QFw `04dcc73` and qhw-admission `ab80d45`. Reconfirm them during implementation.

| Repository | Role in this implementation |
| --- | --- |
| qfw-slurm, branch `hres-integration` | Submission metadata, HRES provider/helper, gateway adaptation, application context, packaging and tests |
| QFw-SLURM-Cluster, branch `hres-integration` | Build the new qfw-slurm with existing HRES-capable Slurm, configure the cluster and run unit/integration and end-to-end simulator tests |
| Slurm | Existing synchronous pre-run, revoke, epilog, Lua plugin arguments and payloads |
| QFw | Existing reserve/release/get/list, runtime identity, credential binding and examples |
| qhw-admission | Existing inline admission, capacity delay and reservation release |
| DEFw | Existing service discovery, lifecycle binding and RPC transport |

## 1. Record baseline and prepare the two branches

Depends on: operator authorization to begin implementation.

- [x] Confirm qfw-slurm `hres-integration`, record its revision and preserve its worktree.
- [x] Confirm QFw-SLURM-Cluster branch `hres-integration` and record its
  starting revision/worktree.
- [x] Read applicable repository/document rules in both repositories.
- [x] Record installed Slurm/QFw/admission/DEFw versions and how the cluster
  build selects source revisions and Python packages.
- [x] Inventory burst-buffer, evaluation and allocation-epoch references in
  source, config, build/install targets, manuals, examples and tests.

- [x] Phase 1 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: branch and dependency records identify exactly which source is tested.

> Phase 1 evidence: both branches confirmed as `hres-integration`;
> baseline native/Python CTest suite passed (8 passed, MUNGE system test skipped).
> Lua and live MUNGE checks are scheduled in the container environment.
> Revisions: qfw-slurm `e940e0a6`, cluster `29bada26`, QFw `04dcc73`,
> Slurm `9879f060`, qhw-admission `ab80d45`.

## 2. Establish metadata sourcing through current interfaces

Depends on: 1. Blocks: 3 through 8.

Read gateway `slurm_verifier.py:VerifiedJob`, `defw_client.py:_admission_payload`,
`slurm/job_submit.lua`, and the existing Slurm HRES Lua `_push_job` and
`_finish_prerun` implementations.

- [x] Define a field/source table for cluster, job ID, SLUID, canonical group ID,
  component membership, UID/GID/username, account/QOS/priority, resolved
  walltime, nodes/layers, workload and credential selection.
- [x] Implement metadata capture/refresh within qfw-slurm using submission/
  modification hooks and gateway-side Slurm reads outside callback handling.
  Match metadata to callback UID/job/execution and canonical quantum request.
- [x] Implement readiness handling: a missing or stale matching snapshot defers
  admission before any QPM reserve. Verify snapshot refresh can progress while
  the job remains pending.
- [x] Resolve partition/default walltime and time-limit changes through
  authoritative current Slurm fields. Validate finite admission limits and
  define handling for an unlimited request using configured site policy.
- [x] Resolve user/group identity for provider credential selection using the
  job owner, preserving account and workload data used by the current adapter.
- [x] Implement safe lock ordering for metadata reads, application lookup and
  callback operations. Snapshot refresh performs controller RPC outside locks
  needed by synchronous HRES callbacks.
- [x] Record detailed QPM diagnostics in qfw-slurm logs/journal and return
  current HRES error codes. Verify the actual Slurm hold reason: its second Lua
  return value is payload, not a custom error message.

- [x] Phase 2 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: metadata becomes ready using current interfaces; reserve/release
callbacks complete without querying the controller or causing circular waits.

> Phase 2 evidence: metadata reader tests pass for nested Slurm SLUID, UID,
> age and blocked-refresh concurrency. Live Slurm job 1 deferred on its first
> pass, then started after snapshot publication without a callback RPC.
> Full container CTest: 10/10 passed with Lua and MUNGE available.

## 3. Consolidate resource mapping and generate HRES submissions

Depends on: 2.

Files: `src/plugin/spank_quantum.c`, `src/native/options.c`,
`plugin_config.c`, `slurm/job_submit.lua`, config mapping examples;
new `config/resources.yaml.example` and mapping generation code as needed.

- [x] Retain the existing nine QPU/workload options on allocator SPANK and their
  validation, numeric bounds and remote metadata propagation.
- [x] Establish one protected site mapping for public QPU name, HRES layer,
  QPM service, eligible nodes and partition policy. Generate required Lua/YAML/
  native views where the consumers require different formats.
- [x] Translate canonical workload into HRES plugin arguments and explicit
  per-QPU resource requests, preserving unrelated licenses and other classical resources.
- [x] Apply equivalent validation/policy to direct HRES requests and
  SPANK-derived requests, including duplicate/conflicting names and bounds.
- [x] Implement `slurm_job_modify` validation and metadata refresh for allowed
  pending updates. Define and enforce consistency of license/workload changes
  and effective partition selection.
- [x] Verify current `MODE_1` per-QPU resource charging and node eligibility
  using Slurm's existing parser and scheduler.
- [x] Update `tests/unit/test_job_submit.lua` and native option/config tests for
  generated syntax, direct submission, edits and policy checks.

- [x] Phase 3 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: the same workload and resource selection reach HRES and QPMd.

> Phase 3 evidence: Lua submission tests and two mapping-generator tests pass.
> Live six-case lifecycle suite passed, including multi-QPU resource charging.
> Default/multiple partition policy and pending partition edits are validated.

## 4. Adapt the native and Python gateway contract

Depends on: 2 and 3.

Files: `include/qsgp/qsgp_types.h`, `qsgp_protocol.h`,
`src/protocol/qsgp_encode.c`, `qsgp_decode.c`,
`src/native/qfw_slurm_native.h`, `reservation_transaction.c`,
`operations.c`, `qsgp_client.c`, gateway `protocol.py`.

- [x] Define bounded HRES reserve, known-set release and application lookup
  records using the metadata established in step 2.
- [x] Include execution identity and local attempt identity so confirmed
  rollback/new attempts and cleanup of known old sets are distinguishable.
- [x] Adapt request-ID construction currently based on allocation epoch to
  the current HRES execution/attempt model.
- [x] Preserve MUNGE protection, expected gateway identity, framing bounds,
  integer precision and native/Python serialization agreement.
- [x] Encode accepted/delayed/rejected and existing unresolved or pending
  cleanup outcomes clearly enough for the HRES callback mapping.
- [x] Remove evaluation message kinds, codecs and operation APIs from
  qfw-slurm and update the protocol version for the new sole contract.
- [x] Update native protocol/interop tests, Python protocol tests and native
  response-processing tests.

- [x] Phase 4 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: both implementations agree on current frames and outcome classification.

> Phase 4 evidence: QSGP v2 native/Python interop, malformed HRES JSON,
> integer precision, authentication and response tests pass in 10/10 CTest.

## 5. Adapt controller authorization and the existing gateway journal

Depends on: 2 and 4.

Files: gateway `authentication.py`, `config.py`, `server.py`,
`slurm_verifier.py`, `service.py`, `journal.py`, `defw_client.py`,
`__main__.py`, config examples and `tests/gateway`.

- [x] Authorize HRES lifecycle operations for the configured controller MUNGE
  identity and use the validated callback/snapshot metadata from step 2.
- [x] Preserve application lookup verification and authenticated ownership
  checks at the gateway boundary.
- [x] Key known accepted context and cleanup records by execution and local
  attempt so requeues and old cleanup callbacks target the correct known set.
- [x] Update journal schema/version validation and current diagnostic/release
  tools for those keys.
- [x] Preserve journaled result replay and known-ID release through current
  QPM APIs, including runtime/generation checks and terminal-state handling.
- [x] Adapt complete-service-set reserve and rollback to HRES. Return confirmed
  delayed only after known earlier accepts have been released.
- [x] Propagate existing QPM release `pending` and unresolved outcomes into the
  current journal/log and operator tools.
- [x] Forward job-owner identity, workload, account/QOS/priority, walltime and
  current credential binding context through `_admission_payload()`.
- [x] Update gateway tests for controller-role checks, metadata readiness,
  known-result replay, exact-set cleanup, normal delay/rollback and current
  unresolved-state reporting.

- [x] Phase 5 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: current QPM APIs supply normal lifecycle behavior and existing
credential selection, with no synchronous gateway callback into Slurm.

> Phase 5 evidence: 97 gateway/inspection tests pass (one host interop skip).
> Pending cleanup is visible and retry targets an exact known attempt; tests
> verify uncertain reserve outcomes remain unresolved after known-ID cleanup.
> Existing journal schema already has scoped operations; no migration needed.

## 6. Implement the synchronous HRES Lua provider and helper

Depends on: 3 through 5.

New files: `slurm/hres_qfw.lua` and a native lifecycle helper under
`src/driver/`. Reuse `qfw_slurm_client` and `qfw_slurm_operations`.

- [x] Implement required context, validation, controller and node/task callbacks
  from the existing HRES interface, with successful no-ops where appropriate.
- [x] Implement synchronous pre-run as one bounded helper call carrying
  validated identity, selected layers and workload.
- [x] Return success/public payload for complete acceptance,
  `ESLURM_HRES_REMOTE_FAIL` for confirmed temporary delay, and an existing
  HRES failure for permanent rejection or unresolved state.
- [x] Implement revoke/controller epilog release of the known accepted set from
  the payload. Record known cleanup outcomes with execution/attempt identity.
- [x] Implement helper input/output validation and process/socket deadlines.
  Choose controller-safe timeout defaults using measured callback duration.
- [x] Adapt readiness maintenance to current QPM health APIs and HRES layer
  enable/disable behavior where used by site configuration.
- [x] Add Lua/helper tests for required callback signatures, outcome mapping,
  exact accepted payload, bounded call behavior and known-set cleanup.

- [x] Phase 6 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: accepted starts, confirmed delays retry through Slurm, and rejected jobs
hold with qfw-slurm diagnostics under the unchanged HRES API.

> Phase 6 evidence: 11/11 container CTest targets pass. Stalled-transport test
> observes delivery and a 250 ms response deadline. Lua tests cover all outcome
> mappings and exact cleanup payloads. Site readiness maintenance is a no-op;
> each admission resolves current QPM readiness using the existing adapter.

## 7. Integrate heterogeneous jobs with current Slurm behavior

Depends on: 2, 3, 5 and 6.

Read current Slurm backfill `_foreach_het_job_start_now`,
`_het_job_start_now`, `_het_job_kill_now`, `_het_job_ready`,
`select_nodes`, and current gateway group-correlation tests.

- [x] Trace and record sequential component start/cleanup using the installed
  Slurm revision and real callback observations.
- [x] Attach the full quantum request to the designated component and map
  accepted context to all authorized application components through the
  existing submission metadata and gateway lookup.
- [x] Implement current-interface group membership and execution correlation
  in qfw-slurm, including application placement in group zero and another group.
- [x] Exercise later-component failure and verify earlier known reservations
  and classical allocations are released through existing group cleanup.
- [x] Verify classical-delay and quantum-delay behavior for the whole job and
  record any mismatch with required semantics for operator review.

- [x] Phase 7 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: real group behavior meets advertised scheduling/cleanup semantics. A
failure is a concrete integration blocker for review, rather than a task to
extend Slurm.

> Phase 7 evidence: 10 live scheduler tests pass, including context on both
> components, whole-group classical and quantum waits, and failed group-one
> application cleanup. Stock Slurm permits HRES licenses only on component zero;
> inherited SPANK metadata is translated there once. Job 14 started component
> zero on hres-node, then component one on hres-node2; both received the same ID.

## 8. Preserve application context and inspection tools

Depends on: 5 through 7.

Files: `spank_quantum.c:inject_reservation_context`, native `environment.c`,
gateway lookup/verifier, inspection `models.py`, `slurm.py`, `qpm.py`,
`sinfo.py`, `squeue.py` and `tests/inspect`.

- [x] Retain canonical `QFW_RESERVATIONS` JSON and remote SPANK environment
  injection for accepted HRES jobs.
- [x] Recognize direct HRES quantum submissions as well as SPANK submissions
  and retain normal handling for classical-only jobs.
- [x] Resolve current known context for batch and repeated `srun` steps,
  including heterogeneous membership and execution changes.
- [x] Adapt inspection joins and status diagnostics to current HRES identity,
  layer mapping, QPM state and known pending cleanup.
- [x] Add context and inspection tests for direct HRES jobs, repeated steps,
  requeue separation, group placement and gateway access denial.

- [x] Phase 8 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: existing QFw clients consume the same accepted reservation-set format.

> Phase 8 evidence: 11/11 aggregate CTest and four focused live context tests
> pass, including direct HRES, repeated steps and both heterogeneous placements.
> Lookup tests reject another owner and a prior SLUID. Inspection uses the
> execution-qualified provider allocation ID to exclude retained older runs.

## 9. Replace packaging, configuration and documentation

Depends on: 3 through 8.

- [x] Remove `slurm/burst_buffer.lua`, `slurm/qfw_slurm_bb.py`, their example
  configs, burst-buffer helper/manual pages and former wait/retry state.
- [x] Replace burst-buffer tests with HRES provider/helper tests and adapt the
  standalone driver CLI and `tests/system/deterministic_gateway.py`.
- [x] Update `CMakeLists.txt`, `cmake/RunQfwSlurmInstallTreeSmoke.cmake`,
  `setup/qfw_slurm_install.sh`, relevant Python entry points, service unit
  and config examples to install the HRES integration.
- [x] Update `man/CMakeLists.txt`, driver/gateway/plugin/overview manuals,
  README and recipes with current HRES configuration and operator commands.
- [x] Install the protected HRES script at the same controller/node path and
  verify current required plugins/dependencies and file permissions.
- [x] Run native, Lua, protocol, gateway, inspection, driver and install-tree
  tests against the HRES artifacts.

- [x] Phase 9 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: a fresh installation exposes HRES as the sole quantum lifecycle path.

> Phase 9 evidence: 11/11 container CTest targets pass with installed HRES
> artifacts, generated YAML, Lua, native/MUNGE system and install-tree checks.
> Active README, manuals and recipes contain no former provider references.
> Existing historical design/report documents remain historical sources.

## 10. Build and configure the cluster on hres-integration

Depends on: 9. Repository: `../QFw-SLURM-Cluster`.

Files: `Dockerfile`, `do_build.sh`, `do_qfw_build.sh`,
`docker-compose.yml`, `do_startup.sh`, `slurm.conf`,
`config/qfw-slurm/`, `test_scripts/test_startup_slurm_files.sh`,
`test_scripts/test_qfw_build_dependencies.sh` and cluster recipes.

- [x] Set qfw-slurm build inputs to branch `hres-integration` and record the immutable
  revision used by the image.
- [x] Select the current existing Slurm revision with the required HRES plugin
  and runtime dependencies, and record current QFw/admission/DEFw revisions.
- [x] Replace Dockerfile burst-buffer copies/links/assertions with HRES script,
  native helper, `resources.yaml`, generated mappings and startup assertions.
- [x] Update `slurm.conf` for HRES and retained SPANK/job-submit integration,
  replacing its quantum burst-buffer configuration.
- [x] Install current credential-provider, gateway and simulator configuration
  with correct ownership and paths.
- [x] Update build/startup tests and cluster recipes for the new installation.
- [x] Build a fresh image, start the cluster and verify actual loaded Slurm
  plugins and imported QFw/admission Python modules.

- [x] Phase 10 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: images and runtime use the recorded qfw-slurm HRES revision and existing
dependency APIs.

> Phase 10 evidence: current-source image ced3c8439a0f built successfully.
> It rebuilds Slurm 9879f060 and QFw 04dcc73 with pinned submodules, using
> qfw-slurm ed6a285. Its 11/11 CTest targets and 11 live scheduler tests pass.
> Cluster startup, dependency and site-service shell tests pass. Both actual
> QPMs report ready; fake IQM uses a synthetic file-backed root credential.

## 11. Run cluster lifecycle tests against NWQSim and fake IQM

Depends on: 10. Add test orchestration/evidence in the cluster repository.

- [x] Start the existing NWQSim QPM using `config/nwqsim-site-runtime.yaml`
  and the procedure in `docs/recipes/start-nwqsim-qpm.md`.
- [x] Start fake IQM using existing QFw fake-IQM service configuration and
  validate readiness and test-user credential selection.
- [x] For each backend, submit an accepted HRES job and verify classical/HRES
  commitment, reservation context, provider result and release.
- [x] Occupy classical nodes, submit a quantum job and verify pending status
  with zero QPM reserve calls. Free nodes and observe automatic admission/start.
- [x] Exhaust quantum capacity, submit a job with available classical nodes and
  verify confirmed delay/rollback leaves no allocated resources. Free capacity
  and observe scheduling retry/start without operator release.
- [x] Submit a permanently rejected quantum workload and verify Slurm hold,
  detailed qfw-slurm diagnostic and absence of launched application.
- [x] Submit invalid classical requirements and verify the actual Slurm
  rejection with no reservation attempt.
- [x] Test multi-QPM normal rollback, repeated application steps, direct HRES
  submission, group-zero/nonzero placement, known-set revoke and normal cancel.
- [x] Verify existing user credential selection and API-key binding and release
  cleanup using NWQSim's configured mode and fake-IQM test credentials.
- [x] Record job IDs, backend/service IDs, known reservation sets, HRES usage,
  callback latency and redacted logs for every scenario.

- [x] Phase 11 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: both backends exercise the actual Slurm lifecycle and pass the same
normal accept/delay/reject and cleanup checks.

> Phase 11 evidence: ten real-provider matrix cases and five additional
> requeue/multi-QPM/context cases pass against NWQSim and credential-backed
> fake IQM. Lookup-denial fault test passes without draining the node.
> Observed 43 HRES responses: median 81.84 ms, maximum 2388.87 ms (cold binding),
> within the 2.5 s gateway / 3 s helper deadlines. Job evidence is in the report.

## 12. Run end-to-end QFw examples and complete evaluation

Depends on: 11. Orchestration changes belong to QFw-SLURM-Cluster.

Existing examples/read-only sources in QFw:
`examples/qfw_qiskit_simple.sh`, `examples/tests/test_qiskit_simple.py`,
`examples/qfw_shim_smoke.sh`, `examples/tests/test_shim_smoke.py`,
`examples/qfw_fake_iqm_stress.sh`, `examples/tests/test_fake_iqm_stress.py`
and `examples/qfw_fake_iqm_services.yaml`.

Cluster references:
`test_scripts/test_qfw_nwqsim_dvm.sh`,
`docs/recipes/run-nwqsim-job.md`,
`docs/recipes/run-heterogeneous-nwqsim-job.md`,
`docs/recipes/run-quantum-stage-through-qfw-slurm.md`,
`shared-dir/shim-smoke.sbatch`, and existing fake-IQM/NWQSim batch examples.

- [x] Inspect existing example options, activation, reservation ownership and
  expected results, then add cluster batch wrappers that run them using the
  HRES-provided reservation set. Exercise examples that can consume an existing
  set rather than accidentally performing an independent reserve lifecycle.
- [x] Run the QFw simple Qiskit example end to end on NWQSim under an HRES
  allocation and verify expected simulator results and reservation cleanup.
- [x] Run the QFw shim smoke example end to end with NWQSim where supported by
  its existing configuration, using the same HRES context. Reviewed: not
  applicable to the configured NWQSim simulator selector; see phase evidence.
- [x] Run the applicable existing QFw examples and fake-IQM stress scenarios
  against fake IQM within the HRES cluster. Record which driver operations
  create their own diagnostic reservations separately from the HRES job set.
- [x] Add runnable cluster regression commands/wrappers for the NWQSim and
  fake-IQM runs and document prerequisites, expected outputs and cleanup.
- [x] Run the qfw-slurm aggregate suite, cluster build/startup tests and new
  end-to-end regression wrappers from the fresh build.
- [x] Review every design evaluation row and checklist result against evidence,
  and update completion notes with real limitations of the current APIs.
- [x] Present both branch revisions, image inputs, test/example results and
  remaining blockers for operator evaluation.

- [x] Phase 12 test and review: run the applicable checks/tests, review the
  resulting changes and evidence against every item listed in this phase,
  resolve any omissions or failures, and record the commands and results.
  Mark this phase complete only after the review confirms all listed work
  is implemented and verified, before starting dependent phases.

Check: NWQSim and fake-IQM end-to-end examples pass with the new integration.
The three documented future QFw items remain recorded limitations.

> Phase 12 evidence: final image
> `sha256:0d660917228b258616a14dfe05e04d0562f590b07ad24b1e4a1a9b4657f9ddb4`
> contains qfw-slurm executable source `b03c528`. CTest: 11/11;
> deterministic scheduler: 12/12; real-provider lifecycle: 16/16;
> QFw examples: 4/4 (NWQSim and fake-IQM Qiskit plus fake-IQM startup and
> admission stress). Conditional NWQSim shim smoke was inspected and is not
> applicable to the simulator provider selector; it is not counted as a pass.
> All three cluster startup/service/dependency scripts pass. The runner is
> `bash test_scripts/hres/run_providers.sh`; cluster phase 12 is `2fc317d`.
> Review confirmed resubmission for admission-field edits, periodic main
> scheduling, exact cleanup, existing authentication/binding and the three
> unchanged future QFw TODOs. Final documentation is committed separately
> from the tested executable source. See the report for full inputs and logs.

## Verification commands

Run from qfw-slurm after implementing its current targets and dependencies:

```bash
cmake -S . -B build-hres -DQFW_SLURM_BUILD_TESTS=ON
cmake --build build-hres
ctest --test-dir build-hres --output-on-failure
PYTHONPATH=gateway python3 -m pytest -q tests/gateway tests/inspect
git diff --check
git status --short
```

Record the exact fresh cluster build/start and end-to-end example commands in
steps 10 through 12 after inspecting the existing scripts' options. Evidence
must identify both simulator backends and the immutable revisions actually run.
