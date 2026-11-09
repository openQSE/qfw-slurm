# HRES integration design

Status: proposed for operator review. Implementation belongs on the `hres-integration`
branch. This document authorizes no implementation changes.

## Implementation scope

Implementation changes belong to qfw-slurm on `hres-integration` and
QFw-SLURM-Cluster on branch `hres-integration`. The cluster branch
builds the new integration against the current repositories, runs integration
tests, and executes existing QFw examples against NWQSim and fake IQM.
Slurm, QFw, qhw-admission and DEFw are consumed through their current APIs.

Three existing QFw shortcomings are explicitly deferred in
[hres-integration-todo.md](hres-integration-todo.md): reserve deduplication and
definitive uncertain-transaction recovery, authenticated caller-to-owner
enforcement, and autonomous expiration of abandoned reservations. This migration
adds no fixes or replacement subsystems for those cases. They are not completion
gates for the HRES integration. Existing credential selection and API-key binding
remain part of the integration, with the current authentication limitations.

## Purpose and scope

Make Hierarchical Resources (HRES) the primary Slurm integration for QFw quantum
resources. Retain the workload parameters collected by allocator SPANK, while
moving admission, reservation, failed-start cleanup, and release to HRES
callbacks. QPMd remains authoritative for quantum admission and reservations.
Slurm owns classical scheduling and the associated HRES capacity accounting.

The design targets the HRES plugin interface in the inspected Slurm `master`
revision `9879f0600a48dcdee2a56ee326f631ca6f72fba6`. The starting qfw-slurm
revision is `e940e0a6002290ba6ebe129d3bbbc3e6301a4af7`. An HRES-capable Slurm
version alone is insufficient: deployment requires the controller pre-run,
revoke, controller epilog, plugin arguments, and payload interfaces described
here. The implementation must establish and check the exact supported version
and plugin ABI before packaging.

There is one integration mode. Remove the burst-buffer integration and its
configuration, helper, retries, packaging, and tests when implementing this
design. Do not retain a runtime switch, deprecated protocol operation, old
configuration reader, or fallback to the former lifecycle. Preserve useful
QPM and gateway mechanisms through their current owning modules rather than
building a second reservation service.

## Required behavior

- A job retains the current quantum workload metadata and public QPU selection.
- Slurm selects suitable classical resources before a binding QPM reservation
  attempt, and commits its node and HRES allocations only after acceptance.
- Temporary quantum unavailability leaves the job pending and eligible for a
  later scheduling attempt. Neither classical allocation nor a QPM reservation
  remains held during that scheduling wait after confirmed rollback.
- A pending job waiting for classical resources consumes no QPM capacity.
- An accepted job exposes one canonical reservation set to its application
  steps. Starting another step does not create a reservation.
- Failed startup, cancellation and normal completion release known accepted
  reservations for the correct execution attempt using current QPM APIs.
  Unknown outcomes retain the limitations documented in the future TODO file.
- Permanent admission rejection produces a visible held job with an actionable
  reason. It does not silently retry or launch the application.

These requirements concern allocation-time co-scheduling. They do not implement
advance reservations in QPMd when an administrator creates a Slurm reservation.
An advance Slurm reservation protects HRES capacity inside Slurm; binding QPM
admission still occurs when its job is scheduled.

## Architecture and ownership

| Component | Responsibility |
| --- | --- |
| Allocator SPANK | Collect and locally validate the existing QPU and workload options on `sbatch` and `salloc` |
| Job-submit Lua | Apply site mapping and policy; translate options into canonical HRES requests and plugin arguments |
| QFW HRES Lua provider | Validate requests; make one bounded controller reservation call; map its outcome to Slurm; invoke revoke and epilog cleanup |
| Native lifecycle client | Encode bounded authenticated controller requests and enforce an overall deadline |
| Gateway | Authenticate controller requests, discover QPM services, coordinate known reservations and rollback, and journal outcomes |
| QPMd | Calculate admission inline and own quantum reservation state and expiration |
| Remote SPANK | Retrieve accepted reservation context and inject `QFW_RESERVATIONS` for application steps |
| Inspection tools | Present Slurm HRES and QPM reservation state using the same identities and resource mapping |

The HRES Lua provider uses a small native helper backed by the common gateway
client library. It replaces the burst-buffer helper rather than wrapping its
CLI or keeping its controller-local allocation files. The gateway journal is
the durable reservation record; HRES payloads carry the operation identity and
accepted public reservation context needed for lifecycle cleanup.

```mermaid
sequenceDiagram
    participant U as sbatch / salloc<br/>+ SPANK
    participant S as Slurm controller<br/>+ HRES
    participant G as QFW gateway
    participant Q as QPMd
    U->>S: HRES request and validated<br/>workload metadata
    S->>S: Select tentative classical nodes<br/>and HRES layers
    S->>G: Authenticated reservation attempt<br/>with verified user identity
    G->>Q: Authenticated reserve<br/>with user credential binding
    Note over Q: Validate credential eligibility<br/>and calculate admission
    Note over Q: On acceptance bind provider<br/>credentials to reservation ID
    Q-->>G: Accepted, delayed, or rejected
    G-->>S: Durable outcome and public<br/>reservation context
    alt QPM accepts the request
        S->>S: Commit classical node<br/>and HRES allocation
        Note over S: Allow the application to start
    else Temporary QPM capacity shortage
        S->>S: Keep queued with no resources allocated<br/>after confirmed rollback
        Note over S: Automatically retry on<br/>a later scheduling pass
    else QPM permanently rejects the request
        S->>S: Hold the job and record<br/>the rejection reason
        Note over S: Requires correction<br/>and release of the hold
    else Reservation outcome is uncertain
        S->>S: Hold the job and record<br/>the uncertainty
        Note over S: Resolve reservation state<br/>before allowing a retry
    end
```

## Workflow sequence diagrams

These diagrams show the primary actors and omit gateway and helper transport
hops. Arrows between HRES and QPMd represent the authenticated integration
through those components. HRES callbacks run inside the Slurm controller.
The sequences describe the proposed integration, including the authoritative
metadata contract that must be completed before implementation. Classical
availability means the scheduler can satisfy the job's node, CPU, memory, and
other classical requirements. HRES capacity must also permit the tentative
selection before a QPM call occurs.

### 1. Credential passing and reservation use

User identity and authorized credential selection reach QPMd. Provider API
keys stay inside QPMd and its provider execution path. Caller-to-owner
validation retains the existing QFw limitation described in the future TODO. qhw-admission owns the
admission decision and reservation record, while QPMd binds the credentials.
This success sequence assumes classical selection has already succeeded.

```mermaid
sequenceDiagram
    actor U as User
    participant P as Allocator SPANK
    participant S as Slurm controller
    participant H as HRES callback
    participant Q as QPMd
    participant C as Credential<br/>provider
    participant A as qhw-admission
    participant J as Application
    U->>P: Submit authenticated job<br/>and quantum metadata
    P->>S: Submit collected metadata<br/>with job request
    S->>S: Establish job-owner identity<br/>and select resources
    S->>H: Pre-run with trusted identity<br/>and workload context
    H->>Q: Authenticated reserve for job owner<br/>and credential selection
    Q->>C: Validate user credential eligibility
    C-->>Q: Authorized selection
    Q->>A: Reserve using workload<br/>and admission context
    A-->>Q: Accepted with reservation ID
    Q->>C: Bind provider credentials to reservation
    C-->>Q: API key and provider configuration<br/>for internal use
    Q-->>H: Accepted reservation ID<br/>with public context
    H-->>S: Success and HRES payload
    S->>S: Commit classical<br/>and HRES allocation
    S->>J: Launch with SPANK-injected<br/>QFW_RESERVATIONS
    J->>Q: API call with existing request context<br/>and reservation ID
    Q->>Q: Apply existing context and active<br/>reservation checks
    Q->>Q: Use bound API key<br/>for provider execution
    Q-->>J: Operation result
```

### 2. Available quantum resources

Slurm has selected classical nodes and HRES capacity. QPMd accepts the binding
reservation, allowing Slurm to commit and launch. Completion releases the
reservation before Slurm returns HRES capacity.

```mermaid
sequenceDiagram
    participant S as Slurm scheduler
    participant H as HRES callback
    participant Q as QPMd
    participant A as qhw-admission
    participant N as Compute nodes<br/>and application
    S->>S: Select tentative classical nodes<br/>and HRES layers
    S->>H: Controller pre-run
    H->>Q: Reserve complete QPU set<br/>for authenticated user
    Q->>A: Calculate admission and reserve
    A-->>Q: Accepted with reservation ID
    Q->>Q: Complete provider credential binding
    Q-->>H: Accepted reservation context
    H-->>S: Success and payload
    S->>S: Commit node and HRES allocation
    S->>N: Launch with accepted<br/>reservation context
    N-->>S: Application and node<br/>epilogs complete
    S->>H: Controller epilog
    H->>Q: Release accepted reservation set
    Q->>A: Release reservation
    A-->>Q: Capacity released
    Q->>Q: Clean up credential binding
    Q-->>H: Release confirmed
    H-->>S: Epilog complete
    S->>S: Return HRES capacity
```

### 3. Delayed quantum resources

A capacity shortage returns a decision immediately. It does not queue a
reservation inside qhw-admission. Any earlier accepts in a multi-QPU attempt
must be released before returning a retryable outcome. Slurm then retries on
a later scheduling pass without holding allocations during the wait.

```mermaid
sequenceDiagram
    participant S as Slurm scheduler
    participant H as HRES callback
    participant Q as QPMd
    participant A as qhw-admission
    S->>S: Select tentative classical nodes<br/>and HRES layers
    S->>H: Controller pre-run
    H->>Q: Reserve complete QPU set
    Q->>A: Calculate admission
    A-->>Q: DELAYED with no new reservation
    Q-->>H: Delayed outcome
    H->>Q: Release any earlier accepts<br/>in this transaction
    Q-->>H: Confirm no reservations remain<br/>for this attempt
    H-->>S: ESLURM_HRES_REMOTE_FAIL
    S->>S: Keep job pending without<br/>committing nodes or HRES
    Note over S,Q: No classical allocation or QPM reservation<br/>held during wait
    S->>S: Later scheduling pass<br/>selects resources again
    S->>H: Repeat pre-run for a new<br/>reservation transaction
```

The rollback arrows represent transaction coordination through the omitted
gateway. With one QPM and a delayed decision, there is nothing to release.
An uncertain outcome is held and recorded for operator inspection using
existing tools, rather than following this confirmed-delay path.

### 4. Rejected quantum resources

A permanent rejection means the request cannot be admitted under current
policy, such as a workload exceeding the device's maximum capacity. Slurm
holds the submitted job and records the reason. It will not retry automatically
until the request or condition is corrected and the hold is released.

```mermaid
sequenceDiagram
    actor U as User or operator
    participant S as Slurm scheduler
    participant H as HRES callback
    participant Q as QPMd
    participant A as qhw-admission
    S->>S: Select tentative classical nodes<br/>and HRES layers
    S->>H: Controller pre-run
    H->>Q: Reserve complete QPU set
    Q->>A: Calculate admission
    A-->>Q: REJECTED with explanation<br/>and no new reservation
    Q-->>H: Permanent rejection reason
    H->>Q: Release any earlier accepts<br/>in this transaction
    Q-->>H: Rollback confirmed
    H-->>S: Pre-run failure with rejection reason
    S->>S: Hold job without committing<br/>nodes or HRES
    S-->>U: Job held with actionable explanation
    Note over U,S: Correction and release of hold<br/>are required before retry
```

Credential eligibility or binding failure also prevents launch. It is handled
before acceptance reaches Slurm, with cleanup of any reservation already made.

### 5. Available classical resources

Classical availability permits a tentative selection. Quantum acceptance is
still required before Slurm commits that selection. This sequence assumes
HRES capacity and QPM admission also permit the request.

```mermaid
sequenceDiagram
    actor U as User
    participant S as Slurm scheduler
    participant H as HRES callback
    participant Q as QPMd
    participant N as Compute nodes<br/>and application
    U->>S: Submit classical requirements<br/>and SPANK quantum metadata
    S->>S: Validate request<br/>and scheduling eligibility
    S->>S: Find available classical nodes<br/>and HRES capacity
    S->>H: Pre-run for tentative selection
    H->>Q: Binding reservation attempt
    Q-->>H: Accepted after admission<br/>and credential binding
    H-->>S: Success with reservation context
    S->>S: Commit classical<br/>and HRES allocation
    S->>N: Launch application using<br/>accepted reservation IDs
```

### 6. Delayed classical resources

The request is valid but no suitable classical allocation is available now.
Slurm leaves it pending without invoking HRES pre-run. QPMd therefore receives
no reservation request during that wait. When nodes become available, Slurm
begins quantum admission for the newly selected resources.

```mermaid
sequenceDiagram
    actor U as User
    participant S as Slurm scheduler
    participant H as HRES callback
    participant Q as QPMd
    U->>S: Submit valid classical<br/>and quantum requirements
    S->>S: Try to select classical nodes<br/>and HRES capacity
    S->>S: Classical nodes currently unavailable
    S-->>U: Job pending with scheduling reason
    Note over H,Q: No pre-run and no QPM reservation request<br/>during wait
    S->>S: Later scheduling pass finds suitable<br/>nodes and HRES capacity
    S->>H: Controller pre-run<br/>for tentative selection
    H->>Q: First binding reservation attempt
    Q-->>H: Admission outcome
    H-->>S: Success or appropriate failure
```

### 7. Rejected classical resources

For a request Slurm rejects at submission, such as an invalid partition or a
classical specification it determines is invalid, no allocation enters the
HRES reservation lifecycle. A valid request that merely cannot run now is the
delayed case above. Some policy restrictions leave jobs pending or held rather
than rejecting submission, according to site configuration. Those paths also
make no QPM reservation until classical selection succeeds.

```mermaid
sequenceDiagram
    actor U as User
    participant S as Slurm controller
    participant H as HRES callback
    participant Q as QPMd
    U->>S: Submit classical<br/>and quantum requirements
    S->>S: Validate partition<br/>and classical request
    S-->>U: Reject submission with explanation
    Note over H,Q: No controller pre-run<br/>and no QPM reservation
    U->>U: Correct invalid request
    U->>S: Submit corrected job
    S->>S: Validate and queue corrected request
```

## Resource model and submission contract

Use one QFW HRES resource per named QPU, with one layer for its eligible
classical nodes. Each resource maps through protected site configuration to
one exact QPM service ID. Resource names use `qpu_` followed by the normalized
public name. Use `MODE_1` for capacity charged once per job. Slurm rebuilds
MODE_1 charges by choosing a sufficient layer, so separate resources preserve
exact QPU selection and accounting for multi-QPU requests.
Counts express site concurrency limits, not qubit
counts or the result of workload-dependent admission calculations. Those
calculations remain in QPMd. Multi-QPU requests explicitly name each required
layer; automatic substitution among QPUs is outside this contract.

Retain `--qpu`, `--workload-kind`, `--circ-count`, `--max-qubits`, `--max-depth`,
`--max-shots`, `--max-one-q-gates`, `--max-two-q-gates`, and
`--max-measurements`. The workload kind and required positive bounds retain
their current validation meaning. Allocator SPANK continues to collect these
options without reserving resources. Reservation options remain invalid on
`srun`.

Job-submit Lua turns the selected QPUs into explicit HRES resource requests and
puts the bounded workload envelope into HRES plugin arguments. It preserves
unrelated licenses and resources. It rejects conflicting duplicate quantum
requests instead of guessing which representation wins. Public names, layer
names, and service IDs share one authoritative protected site mapping; avoid
independent copies in Lua, the gateway, and inspection tools.

Direct HRES submissions must pass the same HRES argument validation and site
policy as SPANK-derived submissions. A user cannot bypass workload bounds or
QPU access policy by submitting licenses directly. Service identities and
trusted job identity come from controller configuration and callback data,
never from user-supplied plugin arguments. The implementation must verify
multi-resource charging and job-node eligibility against the selected
HRES parser and scheduler before finalizing the generated request syntax.

Quantum workload, walltime, account and QOS changes require resubmission.
These admission inputs must not change between snapshot publication and a
callback, which exposes only job ID, SLUID, UID and selected nodes. The
modification hook rejects those edits; it validates partition edits against
site policy and permits unrelated changes such as comments.

## Admission and allocation lifecycle

### Controller pre-run

Use synchronous `hres_controller_job_prerun`. Do not define the optional
asynchronous pre-run: that path allows Slurm to commit nodes and HRES usage
while admission is still running, contrary to the required behavior.

Pre-run receives the selected nodes, resolved layers, workload arguments, user
ID, job ID, and SLUID. It sends a single reservation attempt for the complete
requested QPM set through the gateway. QPM admission is expected to perform
bounded inline calculations. Do not sleep, poll, or retry internally while
holding the Slurm job lock. Slurm owns the next scheduling attempt.

| Gateway outcome | HRES result | Resulting behavior |
| --- | --- | --- |
| Complete set accepted and durably recorded | `slurm.SUCCESS`, payload | Slurm commits nodes and HRES usage and proceeds toward launch |
| Capacity delayed, with no outstanding QPM reservation | `slurm.ESLURM_HRES_REMOTE_FAIL` | Job remains pending without committed nodes or HRES usage |
| Operational failure known to have acquired nothing, or fully rolled back | `slurm.ESLURM_HRES_REMOTE_FAIL` | Scheduler may retry later |
| Permanent admission rejection or invalid request | Other failure | Slurm holds the job with its standard HRES reason; qfw-slurm records the detailed diagnostic in its log/journal |
| Unknown reservation outcome or incomplete rollback | Other failure | Hold and record the unresolved state for operator inspection using existing tools |

Remove the separate non-binding `evaluate` phase from the Slurm integration
and the obsolete operation from the qfw-slurm protocol and tools. A successful
evaluation cannot guarantee later capacity. The binding pre-run attempt is
the authoritative admission decision.

SLURM revoke applies only to HRES pre-runs that returned success. Therefore a
failing pre-run must release its known partial reservations or record unresolved
cleanup through the existing gateway state/tools. It cannot rely on a later
revoke callback.

### Commit failure and normal release

Once pre-run succeeds, a later startup failure invokes
`hres_controller_job_revoke`. Release the exact accepted reservation set using
the execution and transaction identity from its payload. Repeated cleanup uses the existing QPM terminal-state handling.

Normal completion and cancellation after allocation use
`hres_controller_job_epilog`, which runs after node epilogs and before Slurm
returns HRES capacity. It requests release of the same set. Both callbacks
have bounded latency because they also run under controller locks. Failure is
recorded durably for operator inspection and logged with job, run, and QPM identity.
Slurm logs epilog/revoke failures; those return codes do not make Slurm retain
capacity until external cleanup succeeds. The design must account for that
separation rather than assuming a distributed transaction.

### Application context

Retain remote SPANK's read-only gateway lookup and environment injection.
Each application step receives the accepted `QFW_RESERVATIONS` JSON set for
its current execution. The lookup must not reserve, extend, release, or poll QPM admission. A bounded
wait for publication of RUNNING metadata is allowed after pre-run returns.
An absent or unresolved reservation fails launch visibly.

HRES payloads travel in step credentials and are visible to the user. Include
only public reservation identifiers and correlation data. Provider credentials
stay in QPMd. A payload does not automatically become an environment variable;
retaining the existing SPANK handoff avoids assuming such an HRES facility.

## User authentication and provider credential binding

Retain the existing user authentication and provider credential flow. HRES
changes lifecycle placement without removing QPM authorization or credential
eligibility checks. Authentication of the controller transport and authorization
of the represented job owner are separate checks; a trusted controller must
not cause QPMd to select its own service account's provider credentials for a
user job.

The controller supplies authoritative job-owner identity. The gateway forwards
that identity and the existing credential binding context to QPMd through the
authenticated QPM API. QPMd validates credential eligibility before admission.
The qhw-admission library calculates admission and creates a reservation on
acceptance. QPMd's credential provider maps the user's authorized credential
selection to the provider API key and associated provider configuration, then
binds those credentials to that reservation. API-key selection and secret
storage belong to QPMd's credential provider, not the qhw-admission library.

Return acceptance to HRES only after admission and credential binding both
succeed. Preserve the existing cleanup on credential-binding failure and record
unresolved cleanup using the existing gateway behavior. Credential mode
continues to follow site policy, including the existing no-secret mode for
appropriate backends. HRES must not silently fall back to no-secret mode when
credential validation fails.

The application receives the public QPM service ID and reservation ID in
`QFW_RESERVATIONS`. Subsequent QPM operations use that reservation ID with the
existing request context. QPMd applies its current active/expiry and supplied
context checks and internally retrieves the bound provider credentials for
execution. Those checks do not establish authenticated caller-to-owner
identity. That pre-existing shortcoming is deferred in the future TODO.
Applications receive no provider
API keys in HRES arguments, credentials, payloads, or environment variables.
Release and cancellation retain the existing credential-binding cleanup.

## Controller trust and request metadata

The current gateway verifier calls back into Slurm to verify reserve/release
requests. Reusing that path inside synchronous HRES callbacks can deadlock:
the callback holds the controller job lock while the gateway waits for a
controller RPC requiring that lock.

Introduce a controller-authorized request contract for HRES lifecycle calls.
Authenticate the configured controller service identity using the existing
MUNGE transport and restrict this operation to that identity. Supply a bounded
snapshot from the trusted callback plus protected context configuration. The
gateway must make no synchronous Slurm RPC while handling these operations,
including their release, rollback, and error paths. Ordinary user or diagnostic
requests cannot assert controller authority.

The existing HRES Lua job table supplies `job_id`, `sluid`, `user_id`, and
`nodes`. qfw-slurm obtains missing metadata through its submission hooks and
gateway-side Slurm queries performed outside synchronous callback handling.
The implementation must establish a validated snapshot for GID, username,
account, resolved walltime and heterogeneous membership, and match it to the
current callback identity and canonical workload. Cache population and refresh
must not hold locks needed by controller callbacks while waiting for Slurm.
If a matching snapshot is unavailable, defer admission before contacting QPMd.

Job-submit and job-modify normalize the quantum request and protect its
consistency with Slurm fields. Reject or defer unsupported unresolved inputs
rather than supplying invented authoritative values. This metadata work is
within qfw-slurm; the current Slurm HRES interface remains the deployment
contract.

Current HRES Lua treats the second pre-run return as payload, not a diagnostic
string. Use its existing error behavior for a hold and record the QPM detail
in qfw-slurm logs/journal. Verify the actual Slurm-visible reason in cluster
tests rather than promising an enhanced diagnostic interface.

## Identity, transactions, and recovery

Separate the Slurm execution identity from an individual reservation
transaction. Use cluster, job ID, and SLUID to identify the current execution.
A later requeue must not reuse reservations from the previous SLUID.

Within one execution, several scheduling attempts may occur without a new
SLUID. Distinguish new attempts after confirmed rollback from replay of an
already journaled result. The accepted HRES payload identifies the known
reservation set and local attempt to release, so old callbacks cannot target
a newer set.

The gateway reserves the requested QPM services as one set and releases known
earlier accepts if a later service delays or rejects. Confirmed rollback permits
a later scheduling attempt. Preserve existing journal intent, accepted results,
QPM runtime/generation checks and explicit unresolved cleanup records.

Use current QPM reserve, release, get/list and lifecycle APIs. Listing includes
reservation request IDs and metadata and supports operator inspection. It does
not provide definitive resolution of a request that may still execute after
a timeout. The integration holds and reports uncertainty instead of claiming
an empty listing proves that nothing can be reserved later.

No new QPM deduplication, transaction fencing, automatic uncertain-reserve
recovery or autonomous lease-expiration system is part of this migration.
Existing gateway tools remain available for known-reservation cleanup. The
three pre-existing QFw gaps and their consequences are recorded in the future
TODO file. Ordinary capacity-delay handling remains a required behavior;
distributed failure recovery is limited to the capabilities of the current
repositories.

## Heterogeneous jobs and execution lifetime

Preserve ordinary allocations, repeated steps, and heterogeneous applications
as evaluation requirements. HRES callbacks operate on job records; the current
gateway canonicalizes heterogeneous components into an allocation identity.
That behavior does not follow automatically from HRES.

Stock Slurm accepts HRES licenses only on component zero. Translate inherited
SPANK metadata there once; applications may use any component.

Use the current Slurm group scheduling and cleanup paths. Establish how the
full quantum request is attached and how every component retrieves its known
accepted context. Test group-zero and nonzero application placement. Slurm
starts heterogeneous components sequentially and cleans up earlier components
if a later start fails, so demonstrate actual rollback rather than claiming
a group-wide atomic pre-commit callback.

Implement membership and reservation correlation in qfw-slurm using existing
submission and gateway metadata. A failure to meet the desired behavior is
reported for design review rather than handled by changing Slurm or weakening
the advertised behavior. Successful evaluation must show no partial allocation
left across scheduling waits after group cleanup.

Configure reservation lifetime using current resolved walltime, TTL and renew
APIs as appropriate. New admission starts after classical selection, so leases
are not spent in the classical queue. Autonomous release of abandoned expired
reservations remains future work; an expiration timestamp alone is not a
guarantee of background capacity reclamation.

## Health, latency, and configuration

The provider leaves maintenance as a successful no-op. Each pre-run checks
current QPM binding readiness before any reserve call. Unavailable readiness
is a confirmed no-reservation delay. Site layer disable/down controls remain
Slurm administration policy; this integration does not change running jobs
from a cached health observation.

Set an overall deadline for each synchronous callback request, including
process launch, authentication, journal work, discovery, QPM operations, and
rollback. Per-service deadlines alone allow multi-QPM requests to exceed the
controller budget. Measure callback duration and controller responsiveness
under contention before choosing production values. A timeout records an
uncertain outcome for operator inspection; it cannot guarantee rollback finished.

Install the HRES Lua script at the same protected path on controller and nodes,
as required by `hres/lua`, and define required unused node/task callbacks as
successful no-ops. Keep configuration and payloads free of secrets because
HRES distributes them in job credentials. Configure resources, mappings,
controller identity, deadlines, and gateway access through protected site
files. Runtime configuration validation must fail clearly when required HRES
capabilities or mappings are absent.

## Removal and delivery plan

qfw-slurm implementation remains on `hres-integration` until evaluated. Deployment and
cluster test changes belong on QFw-SLURM-Cluster branch `hres-integration`. Replace the former
path completely, including its documentation, manual pages, installation
recipes, example configuration, service assumptions, and tests.

Remove `slurm/burst_buffer.lua`, the burst-buffer helper and configuration,
stage-in evaluation, final reservation wait loops, pre-run `scancel` and
`AdminComment` workarounds, burst-buffer state files, and obsolete build/install
targets. Update the standalone driver to exercise the HRES-era gateway
contract without impersonating a controller. Preserve only current protocol
operations and configuration fields; no old mode remains available.

Implement in this order after design validation:

1. Establish metadata snapshots, execution identity and heterogeneous
   correlation in qfw-slurm using current repository APIs.
2. Adapt gateway controller verification, known-reservation journal handling
   and bounded lifecycle calls to synchronous HRES.
3. Add HRES configuration and lifecycle callbacks; translate retained SPANK
   metadata into canonical HRES requests.
4. Connect application context and inspection to current execution identity.
5. Remove the former integration and update packaging and operational docs.
6. Use the cluster `hres-integration` branch, build the qfw-slurm `hres-integration`
   revision, and evaluate lifecycle scenarios and existing QFw examples against
   NWQSim and fake IQM.

## Evaluation criteria

The branch is complete only when the following behaviors are demonstrated.
Tests added during implementation must exercise these observable outcomes,
including actual controller scheduling rather than Lua callback stubs alone.

| Scenario | Required observation |
| --- | --- |
| Classical nodes unavailable | Job pending; no QPM reservation |
| QPM capacity delayed | Job pending and schedulable later; no committed nodes, charged HRES, or leftover QPM reservation after rollback |
| Capacity becomes available | A later scheduling attempt accepts and launches without operator release |
| Admission accepted | One reservation per requested QPM; matching node/HRES commitment |
| Direct HRES request with invalid metadata | Same rejection and policy enforcement as SPANK-derived requests |
| User and provider authentication | Job-owner identity selects the authorized provider credential binding rather than the controller account |
| Missing, invalid, or failed credential binding | No accepted launch context or leftover reservation after confirmed cleanup |
| Existing QPM execution validation | Current active/expiry and supplied-context checks behave as before; caller-to-owner enforcement remains future work |
| Provider execution and release | QPM uses the bound API key internally and cleans up the binding on release without exposing secrets to the job |
| Multiple QPMs with a later delay or rejection | Earlier accepts released before retry eligibility |
| Reservation reply lost | Record uncertainty and hold visibly; automatic deduplication and definitive recovery remain future work |
| Later Slurm startup failure | Revoke releases the exact successful transaction; a later attempt can reserve anew |
| Permanent rejection | Visible Slurm hold and detailed qfw-slurm log/journal diagnostic; application never launches |
| Completion, cancellation, and repeated cleanup | Known accepted sets released using current terminal-state semantics |
| Multiple application steps | Same accepted tuples; no new reservation |
| Heterogeneous placement in group zero and another group | Correct allocation identity and common context; no partial allocation held across scheduling waits |
| Requeue and restart | Known journal/context entries are separated by execution; QPM restart invalidates old IDs under current behavior |
| Gateway or QPM failure during release | Slurm can finish and unresolved known cleanup remains visible in existing state/tools |
| NWQSim and fake IQM | Fresh cluster build passes integration tests and existing end-to-end QFw examples on both backends |
| Concurrent submissions and QPM contention | Capacity limits hold and synchronous callbacks stay within the controller latency budget |
| Gateway handling of controller callbacks | No callback into Slurm RPC; no job-lock deadlock |
| Clean installation | HRES is mandatory; no burst-buffer files, targets, operations, or compatibility switches remain |

Evaluation uses the current Slurm and QFw APIs. Metadata sourcing and
heterogeneous behavior must be demonstrated in qfw-slurm and the cluster.
The three deferred QFw gaps are recorded limitations, not implementation tasks
or reasons to expand repository scope.

## Source references

- Slurm `src/slurmctld/node_scheduler.c`: HRES pre-run precedes
  `select_g_job_begin()` and `allocate_nodes()`; remote failure leaves pending.
- Slurm `src/interfaces/hres.h` and `src/interfaces/hres.c`: callback ordering,
  payloads, success-only revoke, and controller epilog contract.
- Slurm `src/plugins/hres/lua/hres_lua.c`: Lua job fields and asynchronous
  pre-run launch deferral.
- Slurm `src/slurmctld/licenses.c`: layer selection, explicit charges, and
  capacity commitment.
- Slurm `doc/html/hres.shtml`: controller locking, plugin arguments, payload
  visibility, maintenance, node callback requirements, and failure behavior.
- qfw-slurm `src/plugin/spank_quantum.c`, `slurm/job_submit.lua`, and
  `gateway/qfw_slurm_gateway/{service,slurm_verifier,journal,defw_client}.py`:
  retained metadata, transport integration, current Slurm RPC verification,
  reservation transactions, and QPM adapter behavior.
