# Test the HRES Slurm integration

Use Slurm 26.11 with `hres/lua`, matching native libraries, MUNGE, a ready QPM
and an authenticated gateway. Configure the gateway to use the same protected
native resource mapping as the controller and remote plugin.

## Configure resources

Install `job_submit.lua` and `hres_qfw.lua` under `/etc/slurm`. Keep these and
`/etc/openqse/qfw-slurm/plugin.conf` root-owned and not writable by users.
Load `spank_quantum.so` through `PlugStackConfig`, and set `JobSubmitPlugins=lua`.
Generate both views from the native resource mapping in the QFw environment:

```bash
python -m qfw_slurm_gateway.resources \
  --config /etc/openqse/qfw-slurm/plugin.conf \
  --nodes 'c[1-8]' --partition normal --count 4 \
  --lua-output /etc/openqse/qfw-slurm/resources.lua \
  --yaml-output /etc/slurm/resources.yaml
chmod 0644 /etc/slurm/resources.yaml /etc/openqse/qfw-slurm/resources.lua
```

Copy the protected HRES script and generated files to the matching local paths
on compute nodes. Configure `slurm.resource-config` in gateway YAML to the
native mapping path. The native helper defaults to
`/usr/libexec/qfw-slurm/qfw-slurm-hres`; use generator `--helper` with a site
prefix when needed. Restart Slurm after initial HRES configuration.
The example native request deadline is 3000 ms. HRES pre-run holds the job lock,
so choose a measured short bound and a gateway deadline within that bound.

## Allocate and inspect application context

Submit the workload bounds to `salloc`, before Slurm assigns nodes:

```bash
salloc --partition=normal \
  --nodes=1 \
  --ntasks=1 \
  --time=00:05:00 \
  --qpu=nwqsim \
  --workload-kind=quantum \
  --circ-count=1 \
  --max-qubits=5 \
  --max-depth=20 \
  --max-shots=64
```

Inside the allocation, inspect two application steps:

```bash
srun /bin/sh -c 'printf "%s\n" "${QFW_RESERVATIONS}"'
srun /bin/sh -c 'printf "%s\n" "${QFW_RESERVATIONS}"'
```

Both must print the same canonical tuple set. Neither step creates another
QPM reservation. Confirm that the allocator-only options are rejected by
`srun`:

```bash
if srun --qpu=nwqsim /bin/true; then
  echo "ERROR: srun accepted an allocator-only option" >&2
  exit 1
fi
```

## Run a QFw application with the accepted reservation

```bash
export QFW_SHARED_ROOT=/workspace/qfw-container-base
export QFW_RUN_BASE_DIR="${HOME}/qfw-runs"
mkdir -p "${QFW_RUN_BASE_DIR}"

source /opt/openqse/qfw/bin/qfw-activate \
  --venv /opt/openqse/qfw-venv
qfw-setup --site-config /etc/openqse/qfw/site.yaml

qfw-srun --nodes 1 --ntasks 1 \
  "${QFW_SHARE_DIR}/examples/tests/test_qiskit_simple.py" 5 nwqsim

qfw-teardown
qfw-deactivate
```

The backend uses the reservation tuple injected into the `qfw-srun` step. It
must not call the allocation reserve API again.

## Verify scheduling and cleanup

Classical waiting must cause zero QPM reserve calls. Temporary quantum delay
must leave the job pending, with node `CPUAlloc=0`, HRES `Used=0` and confirmed
QPM rollback. A pending job can retain a tentative node name in JOB_INFO;
check node allocation and license accounting to establish that resources are
free. After capacity returns, Slurm retries without `scontrol release`.
A permanent rejection produces `JobHeldAdmin`; inspect gateway diagnostics.
Quantum workload, walltime, account and QOS edits require resubmission so
metadata publication cannot race an admission-input change.

For heterogeneous jobs place resource options on component zero. Applications
can run with `srun --het-group=0` or `--het-group=1`. The hook suppresses
inherited SPANK metadata on later components, because stock Slurm permits
licenses only on the leader.

After normal completion or cancellation, inspect the known attempt:

```bash
qfw-slurm-gateway --config /etc/openqse/qfw-slurm/gateway.yaml status JOB_ID
```

The `hres_attempts` entry must be `released`. For incomplete known-ID cleanup,
select the exact SLUID and attempt from that output and run:

```bash
qfw-slurm-gateway-launch --config /etc/openqse/qfw-slurm/gateway.yaml \
  retry-release JOB_ID --sluid EXECUTION --attempt-id ATTEMPT
```

An uncertain reserve remains unresolved after known-ID cleanup. Do not release
a held job until its existing reservation uncertainty is resolved operationally.
