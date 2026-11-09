local option_prefix = "_SLURM_SPANK_OPTION_spank_quantum_"
local resources_file = os.getenv("QFW_SLURM_RESOURCES_FILE") or
	"/etc/openqse/qfw-slurm/resources.lua"
local policy = dofile(resources_file)

local option_names = {
	qpu = "qpu",
	workload_kind = "workload",
	circ_count = "circuits",
	max_qubits = "qubits",
	max_depth = "depth",
	max_shots = "shots",
	max_one_q_gates = "oneq",
	max_two_q_gates = "twoq",
	max_measurements = "measurements",
}

local required = {
	"qpu", "workload_kind", "circ_count", "max_qubits", "max_depth",
	"max_shots",
}

local numeric = {
	"circ_count", "max_qubits", "max_depth", "max_shots",
	"max_one_q_gates", "max_two_q_gates", "max_measurements",
}

local canonical_order = {
	"qpu", "workload_kind", "circ_count", "max_qubits", "max_depth",
	"max_shots", "max_one_q_gates", "max_two_q_gates",
	"max_measurements",
}

local function collect_options(environment)
	local values = {}
	if environment == nil then
		return values
	end
	for _, entry in pairs(environment) do
		local key, value = string.match(entry, "^([^=]+)=(.*)$")
		if key ~= nil and string.sub(key, 1, #option_prefix) ==
			option_prefix then
			local name = string.sub(key, #option_prefix + 1)
			if option_names[name] == nil then
				return nil, "unknown qfw-slurm option metadata: " .. name
			end
			if values[name] ~= nil then
				return nil, "duplicate qfw-slurm option metadata: " .. name
			end
			values[name] = value
		end
	end
	return values
end

local function map_qpus(value, partition)
	local mapped = {}
	local seen = {}
	if not partition or partition == "" then
		return nil, "quantum jobs require a resolved partition"
	end
	for name in string.gmatch(value, "[^,]+") do
		if not string.match(name, "^[A-Za-z0-9_.-]+$") then
			return nil, "invalid QPU resource name"
		end
		local service_id = policy.resources[name]
		if service_id == nil then
			return nil, "unknown QPU resource: " .. name
		end
		for selected in string.gmatch(partition or "", "[^,]+") do
			local rule = policy.partitions and policy.partitions[selected]
			if not rule or not rule.allowed or not rule.allowed[name] then
				return nil, "QPU resource is not allowed in partition " .. selected
			end
		end
		if seen[service_id] then
			return nil, "duplicate QPM service: " .. service_id
		end
		seen[service_id] = true
		table.insert(mapped, name)
	end
	if #mapped == 0 then
		return nil, "at least one QPU resource is required"
	end
	table.sort(mapped)
	return mapped
end

local function directive(job_desc)
	local values, err = collect_options(job_desc.spank_job_env)
	if values == nil then
		return nil, err
	end
	if next(values) == nil then
		return ""
	end
	for _, name in ipairs(required) do
		if values[name] == nil or values[name] == "" then
			return nil, "missing required option --" ..
				string.gsub(name, "_", "-")
		end
	end
	for _, name in ipairs(numeric) do
		local bound = name == "max_qubits" and "4294967295" or
			"18446744073709551615"
		if values[name] ~= nil and (not string.match(values[name], "^[1-9][0-9]*$") or
			#values[name] > #bound or
			(#values[name] == #bound and values[name] > bound)) then
			return nil, "invalid numeric option --" ..
				string.gsub(name, "_", "-")
		end
	end
	if values.workload_kind ~= "quantum" and
		values.workload_kind ~= "hybrid" then
		return nil, "invalid --workload-kind"
	end
	local services
	services, err = map_qpus(values.qpu, job_desc.partition)
	if services == nil then
		return nil, err
	end
	values.qpu = table.concat(services, "+")
	local fields = {}
	for _, name in ipairs(canonical_order) do
		if values[name] ~= nil then
			local key = name == "qpu" and "qpus" or option_names[name]
			table.insert(fields, key .. "=" .. values[name])
		end
	end
	local args = table.concat(fields, ",")
	local licenses = {}
	for _, name in ipairs(services) do
		table.insert(licenses, "qpu_" .. string.gsub(name, "[^A-Za-z0-9_]", "_") ..
			":1[" .. args .. "]")
	end
	local output = table.concat(licenses, ";")
	if #output > 2048 then
		return nil, "QFW HRES request exceeds 2048 bytes"
	end
	return output
end

local function validate_hres(licenses, partition)
	if not licenses or not string.find(licenses, "qpu_", 1, true) then
		return true
	end
	local quantum, first = {}, nil
	for item in string.gmatch(licenses, "[^;]+") do
		if string.find(item, "qpu_", 1, true) then
			local args = string.match(item, "^qpu_[A-Za-z0-9_]+:1%[(.*)%]$")
			if not args then return false end
			if first and args ~= first then return false end
			first = args
			table.insert(quantum, item)
		end
	end
	if not first then return false end
	local reverse = {}
	for name, key in pairs(option_names) do reverse[key] = name end
	reverse.qpus = "qpu"
	local env, seen = {}, {}
	for field in string.gmatch(first, "[^,]+") do
		local key, value = string.match(field, "^([^=]+)=([^=]+)$")
		if not key or not reverse[key] or seen[key] then return false end
		seen[key] = true
		if key == "qpus" then value = string.gsub(value, "%+", ",") end
		table.insert(env, option_prefix .. reverse[key] .. "=" .. value)
	end
	local expected = directive({spank_job_env=env, partition=partition})
	table.sort(quantum)
	return expected ~= nil and table.concat(quantum, ";") == expected
end

function slurm_job_submit(job_desc, part_list, submit_uid)
	if not job_desc.partition or job_desc.partition == "" then
		for name, partition in pairs(part_list or {}) do
			if partition.flag_default == 1 then
				job_desc.partition = name
				break
			end
		end
	end
	if job_desc.account == nil or job_desc.account == "" then
		slurm.user_msg("qfw-slurm: an account is required; use --account/-A")
		return slurm.ERROR
	end
	-- sbatch propagates SPANK metadata to every heterogeneous component.
	-- Stock Slurm accepts licenses only on component zero.
	local output, err = "", nil
	if not job_desc.het_job_offset or job_desc.het_job_offset == 0 or
		job_desc.het_job_offset >= 4294967294 then
		output, err = directive(job_desc)
	end
	if output == nil then
		slurm.user_msg("qfw-slurm: " .. err)
		return slurm.ERROR
	end
	if output ~= "" then
		if job_desc.licenses and string.find(job_desc.licenses, "qpu_", 1, true) then
			return slurm.ERROR
		end
		job_desc.licenses = (job_desc.licenses and job_desc.licenses ~= "" and
			job_desc.licenses .. ";" or "") .. output
	end
	if not validate_hres(job_desc.licenses, job_desc.partition) then
		slurm.user_msg("qfw-slurm: invalid quantum HRES request")
		return slurm.ERROR
	end
	return slurm.SUCCESS
end

function slurm_job_modify(job_desc, job_ptr, part_list, modify_uid)
	if job_ptr.licenses and string.find(job_ptr.licenses, "qpu_", 1, true) then
		-- These admission inputs are absent from the HRES callback. Keep
		-- them immutable so an update cannot race the background snapshot.
		local time = job_desc.time_limit
		if (time and time ~= 4294967294 and time ~= job_ptr.time_limit) or
			(job_desc.account and job_desc.account ~= job_ptr.account) or
			(job_desc.qos and job_desc.qos ~= job_ptr.qos) then
			slurm.user_msg("qfw-slurm: resubmit to change quantum walltime, account or QOS")
			return slurm.ERROR
		end
	end
	if job_desc.partition and not validate_hres(job_ptr.licenses, job_desc.partition) then
		slurm.user_msg("qfw-slurm: quantum resources are not allowed in partition")
		return slurm.ERROR
	end
	if job_desc.licenses and (string.find(job_desc.licenses, "qpu_", 1, true) or
		(job_ptr.licenses and string.find(job_ptr.licenses, "qpu_", 1, true))) then
		-- Quantum metadata is submitted as one canonical request. Resubmit to
		-- change it so callback snapshots cannot mix old bounds with new QPUs.
		slurm.user_msg("qfw-slurm: resubmit the job to change quantum resources")
		return slurm.ERROR
	end
	return slurm.SUCCESS
end

if os.getenv("QFW_SLURM_LUA_TEST") == "1" then
	return {directive = directive, collect_options = collect_options,
		validate_hres = validate_hres}
end
