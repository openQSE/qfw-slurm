-- Installed at the same protected path on controller and compute nodes.
local function quote(value)
	return "'" .. string.gsub(tostring(value), "'", "'\\''") .. "'"
end

local function json(value)
	local kind = type(value)
	if kind == "number" then return tostring(value) end
	if kind == "string" then
		return '"' .. string.gsub(value, '[%z\1-\31\\"]', function(c)
			return string.format("\\u%04x", string.byte(c))
		end) .. '"'
	end
	if kind == "table" then
		local items = {}
		for key, item in pairs(value) do
			table.insert(items, json(key) .. ":" .. json(item))
		end
		table.sort(items)
		return "{" .. table.concat(items, ",") .. "}"
	end
	error("unsupported HRES JSON value")
end

local function call(ctx, job, prep, operation)
	local config = ctx.config
	local helper = config.helper or "/usr/libexec/qfw-slurm/qfw-slurm-hres"
	local client = config.client_config or "/etc/openqse/qfw-slurm/plugin.conf"
	local request = {
		operation = operation, job_id = job.job_id, uid = job.user_id,
		sluid = job.sluid, args = prep.plugin_args or {},
		payload = prep.payload or "",
	}
	local stream = io.popen(quote(helper) .. " " .. quote(client) .. " " ..
		quote(json(request)), "r")
	if not stream then return slurm.ERROR end
	local output = stream:read(32769)
	local ok = stream:close()
	if not ok or not output or #output > 32768 then
		slurm.log_info("qfw-slurm: helper failed for job %s", tostring(job.job_id))
		return slurm.ERROR
	end
	local code, payload = string.match(output, "^(%d+)\n(.*)$")
	if code == "0" then return slurm.SUCCESS, payload end
	if code == "10" and operation == "reserve" then
		return slurm.ESLURM_HRES_REMOTE_FAIL
	end
	slurm.log_info("qfw-slurm: job %s %s: %s", tostring(job.job_id),
		operation, payload or "invalid helper response")
	return slurm.ERROR
end

function hres_create_context(ctx, layers) return slurm.SUCCESS end
function hres_destroy_context(ctx) return slurm.SUCCESS end
function hres_maintenance(ctx, layers) return slurm.SUCCESS end

function hres_validate_args(ctx, args)
	if args.workload ~= "quantum" and args.workload ~= "hybrid" then
		return slurm.ERROR
	end
	if not args.qpus or not string.match(args.qpus, "^[A-Za-z0-9_.%+%-]+$") then
		return slurm.ERROR
	end
	local allowed = {qpus=true, workload=true, circuits=true, qubits=true,
		depth=true, shots=true, oneq=true, twoq=true, measurements=true}
	for key, value in pairs(args) do
		if not allowed[key] then return slurm.ERROR end
		if key ~= "qpus" and key ~= "workload" and
			not string.match(value, "^[1-9][0-9]*$") then
			return slurm.ERROR
		end
	end
	for _, key in ipairs({"circuits", "qubits", "depth", "shots"}) do
		if not args[key] then return slurm.ERROR end
	end
	return slurm.SUCCESS
end

function hres_controller_job_prerun(ctx, job, prep)
	return call(ctx, job, prep, "reserve")
end
function hres_controller_job_revoke(ctx, job, prep)
	return call(ctx, job, prep, "release")
end
function hres_controller_job_epilog(ctx, job, prep)
	return call(ctx, job, prep, "release")
end
function hres_node_job_prolog(prep, job) return slurm.SUCCESS end
function hres_node_job_epilog(prep, job) return slurm.SUCCESS end
function hres_node_task_prolog(prep, job, local_id, global_id) return slurm.SUCCESS end
function hres_node_task_epilog(prep, job, local_id, global_id) return slurm.SUCCESS end
function hres_node_user_task_prolog(prep, job, local_id, global_id) return slurm.SUCCESS end
