# HRES integration future TODO

These are existing QFw shortcomings identified while reviewing HRES integration
against QFw revision `04dcc73`. They are deferred future work, not requirements
or completion gates for the current migration. The current implementation scope
is qfw-slurm on `hres-integration` and QFw-SLURM-Cluster on `hres-integration`. No fixes,
replacement recovery/authentication systems, or compensating work for these
three cases are added to that scope.

The active work is defined by [the design](hres-integration.md) and
[implementation checklist](hres-integration-implementation.md). Future work
below requires a separate task and review.

## 1. Reserve deduplication and definitive uncertain-transaction recovery

Current behavior: `QFw/services/util/qpm/controller.py:reserve_admission`
allocates a fresh reservation for repeated calls even when `request_id` is
identical. The gateway journal can replay a recorded result but cannot make a
QPM operation idempotent when the QPM reply was lost. A mock-backed probe of
the current controller produced reservation IDs 100 and 101 from identical
requests.

Existing `get_reservation` and `list_reservations` expose request IDs and
request metadata, so they can identify completed records. An empty list does
not establish that an earlier request cannot execute later. There is no
established abandoned-transaction fence in the current QPM API.

Consequence retained by this migration: uncertain reserve responses can require
operator inspection and cleanup, and retrying them can create duplicates.
Routine delayed admission and confirmed rollback still work normally.

Future work: define authenticated execution/transaction identity, duplicate
request behavior, definitive in-flight status and late-reserve versus release
semantics. Evaluate the smallest change to the existing QPM API and journal.

## 2. Authenticated caller-to-owner enforcement

Current behavior: QPMd's credential provider selects the user's API key using
supplied owner/binding context. This credential eligibility and binding flow
exists and is retained. It is distinct from validating that the caller may
represent that owner.

Relevant code is `QFw/services/util/qpm/controller.py:_admission_request`,
`_require_reservation_matches_context_locked`, lifecycle reserve/release
methods, `request.py`, and `credentials.py`. Inspected lifecycle methods pass
or record a token without authenticating it. Execution validation checks
supplied resource/job/session/operation context but does not establish
authenticated owner identity; omitted fields can skip comparisons.

A mock-backed probe accepted an owner-only mismatch for the same job ID with
`auth_disabled=False`; release also accepted an unrelated token. These probes
exercise QPM application logic and do not characterize every deployed network
or service-access restriction.

Consequence retained by this migration: existing transport trust and access
controls remain important. The integration does not claim new authenticated
owner enforcement inside QPMd. qfw-slurm continues its own MUNGE checks,
controller-role checks and job-owner propagation, and QPMd continues existing
credential eligibility, provider API-key binding and execution checks.

Future work: establish verified caller identity or trusted scheduler delegation,
bind it to reservation ownership, and enforce it across reserve, execution,
lookup and release without exposing provider secrets.

## 3. Autonomous expiration of abandoned reservations

Current behavior: QPMd checks expiration during execution-related operations
and has cancellation-aware expiration helpers. Its background completion purge
cleans completion records rather than periodically expiring admission leases.
The underlying qhw-admission library supplies an explicit expiration API.

Relevant code is `QFw/services/util/qpm/controller.py` functions
`_require_reservation_not_expired`, `_close_expired_reservations`,
`_purge_completion_queues_locked`, and `admission.py:expire_reservations`.

Consequence retained by this migration: a TTL alone does not establish eventual
capacity reclamation when a reservation is abandoned and no operation triggers
expiration. Known reservations can still be explicitly released using current
gateway/QPM tools. QPM restart currently invalidates old reservations and
preserves the reservation-ID sequence rather than restoring active state.

Future work: schedule admission expiration using existing cancellation and
credential cleanup paths, and verify reclamation when controller and gateway
are unavailable while QPMd remains running.

## Investigation evidence

The read-only QFw review ran 60 existing tests successfully across
`test_qpm_admission.py`, `test_qpm_request_context.py`,
`test_qpm_lifecycle_binding.py`, `test_reservation_sequence.py` and
`test_qfw_reservation_set.py`, plus the targeted mock-backed probes above.
Those tests establish current behavior, not completion of these future items.
