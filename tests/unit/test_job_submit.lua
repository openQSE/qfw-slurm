local source = arg[1]
local resources = arg[2]

slurm = {
	SUCCESS = 0,
	ERROR = 1,
	user_msg = function(message) end,
}

local function check(condition, message)
	if not condition then
		error(message)
	end
end

local prefix = "_SLURM_SPANK_OPTION_spank_quantum_"
local function environment(overrides)
	local values = {
		qpu = "nwqsim",
		workload_kind = "quantum",
		circ_count = "2",
		max_qubits = "5",
		max_depth = "120",
		max_shots = "1024",
	}
	for key, value in pairs(overrides or {}) do
		values[key] = value
	end
	local output = {}
	for key, value in pairs(values) do
		if value ~= false then
			table.insert(output, prefix .. key .. "=" .. value)
		end
	end
	return output
end

local original_getenv = os.getenv
os.getenv = function(name)
	if name == "QFW_SLURM_RESOURCES_FILE" then
		return resources
	end
	if name == "QFW_SLURM_LUA_TEST" then
		return "1"
	end
	return original_getenv(name)
end
local module = dofile(source)
os.getenv = original_getenv

local output, err = module.directive({
	spank_job_env = environment(),
	partition = "quantum",
})
check(err == nil, err)
check(output == "qpu_nwqsim:1[qpus=nwqsim,workload=quantum," ..
	"circuits=2,qubits=5,depth=120,shots=1024]", output)
check(module.validate_hres(output, "quantum"), "direct HRES validation")
check(not module.validate_hres("qpu_nwqsim:1", "quantum"), "missing metadata")
check(not module.validate_hres(output .. ";" .. output, "quantum"), "duplicate HRES")

output, err = module.directive({spank_job_env = nil})
check(output == "" and err == nil, "ordinary jobs must be unchanged")

output, err = module.directive({
	spank_job_env = environment({max_shots = false}),
	partition = "quantum",
})
check(output == nil and string.find(err, "max%-shots"),
	"missing fields must fail")

output, err = module.directive({
	spank_job_env = environment({max_shots = "1x"}),
	partition = "quantum",
})
check(output == nil and string.find(err, "numeric"),
	"malformed numbers must fail")

local duplicate = environment()
table.insert(duplicate, prefix .. "qpu=nwqsim")
output, err = module.directive({
	spank_job_env = duplicate,
	partition = "quantum",
})
check(output == nil and string.find(err, "duplicate"),
	"duplicates must fail")

output, err = module.directive({
	spank_job_env = environment({qpu = "missing"}),
	partition = "quantum",
})
check(output == nil and string.find(err, "unknown QPU"),
	"unknown resources must fail")

for _, overrides in ipairs({{max_qubits="4294967296"},
	{max_shots="18446744073709551616"}}) do
	output, err = module.directive({spank_job_env=environment(overrides), partition="quantum"})
	check(output == nil, "overflow must fail")
end
output = module.directive({spank_job_env=environment(), partition="quantum,denied"})
check(output == nil, "all selected partitions must allow the QPU")
local job = {account="test", spank_job_env=environment()}
check(slurm_job_submit(job, {quantum={flag_default=1}}, 0) == slurm.SUCCESS,
	"default partition policy must be resolved")
check(job.partition == "quantum", "resolved partition")
local member = {account="test", spank_job_env=environment(), het_job_offset=1}
check(slurm_job_submit(member, {quantum={flag_default=1}}, 0) == slurm.SUCCESS,
	"inherited component metadata must be accepted")
check(member.licenses == nil, "only group zero carries HRES licenses")
check(slurm_job_modify({partition="denied"}, job, {}, 0) == slurm.ERROR,
	"partition change must enforce resource policy")
job.time_limit = 5
check(slurm_job_modify({time_limit=10}, job, {}, 0) == slurm.ERROR,
	"walltime updates must not race admission metadata")
check(slurm_job_modify({time_limit=4294967295}, job, {}, 0) == slurm.ERROR,
	"unlimited walltime is an explicit update, not the unchanged sentinel")
check(slurm_job_modify({account="another"}, job, {}, 0) == slurm.ERROR,
	"account updates must not race credential scope")
check(slurm_job_modify({qos="another"}, job, {}, 0) == slurm.ERROR,
	"QOS updates must not race admission scope")
check(slurm_job_modify({time_limit=4294967294, name="renamed"}, job, {}, 0) == slurm.SUCCESS,
	"unrelated pending edits remain allowed")
