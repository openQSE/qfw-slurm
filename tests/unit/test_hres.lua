local requests = {}
local response = "0\n12345"
slurm = {SUCCESS=0, ERROR=1, ESLURM_HRES_REMOTE_FAIL=99,
	log_info=function(...) end}
local original = io.popen
io.popen = function(command, mode)
	table.insert(requests, command)
	return {read=function() return response end, close=function() return true end}
end
dofile(arg[1])
assert(hres_controller_job_async_prerun == nil)
local args = {qpus="nwqsim", workload="quantum", circuits="1", qubits="2",
	depth="1", shots="10"}
assert(hres_validate_args({}, args) == slurm.SUCCESS)
local ctx = {config={}}
local job = {job_id=7, user_id=1000, sluid="run-a"}
local prep = {plugin_args=args}
local rc, payload = hres_controller_job_prerun(ctx, job, prep)
assert(rc == slurm.SUCCESS and payload == "12345")
assert(#requests == 1)
response = "10\ninsufficient credits"
assert(hres_controller_job_prerun(ctx, job, prep) == 99)
assert(#requests == 2)
response = "20\nrequest exceeds capacity"
assert(hres_controller_job_prerun(ctx, job, prep) == slurm.ERROR)
assert(#requests == 3)
response = "0\nreleased"
prep.payload = payload
assert(hres_controller_job_revoke(ctx, job, prep) == slurm.SUCCESS)
assert(hres_controller_job_epilog(ctx, job, prep) == slurm.SUCCESS)
assert(string.find(requests[4], '"payload":"12345"', 1, true))
io.popen = original
