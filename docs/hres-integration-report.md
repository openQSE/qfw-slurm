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

## Phase 2 work

Added a background metadata snapshot reader with nonblocking callback reads,
UID/SLUID matching, age checks and complete snapshot replacement. Its RPC runs
outside the cache lock. Wiring to the lifecycle path and submission validation
remain to be completed before phase 2 is checked off.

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

## Resource model correction

Source inspection found `hres_job_resolve()` rebuilds MODE_1 charges by
choosing one sufficient layer. Separate `qpu_<name>` HRES resources are used
for exact named QPUs, each with a single eligible-node layer. Every resource's
callback participates in one full-set gateway reservation, receiving the same
known attempt payload. This preserves the user-facing selection and multi-QPU
accounting without modifying Slurm.
