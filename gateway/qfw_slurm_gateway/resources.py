"""Generate Slurm HRES and submission mappings from the native site mapping."""

import argparse
import configparser
import json
import re
from pathlib import Path

import yaml


def generate(config, nodes, partition, count, script, helper):
    mapping = configparser.ConfigParser(interpolation=None)
    if not mapping.read(config):
        raise ValueError("resource configuration is missing")
    resources = {}
    names = set()
    yaml_resources = []
    for section in mapping.sections():
        match = re.fullmatch(r'resource "([A-Za-z0-9_.-]+)"', section)
        if not match:
            if section != "gateway":
                raise ValueError(f"invalid resource section {section}")
            continue
        name = match[1]
        resource = "qpu_" + re.sub(r"[^A-Za-z0-9_]", "_", name)
        if resource in names:
            raise ValueError("QPU names collide after HRES normalization")
        names.add(resource)
        resources[name] = mapping.get(section, "service_id")
        yaml_resources.append({
            "resource": resource, "mode": "MODE_1",
            "plugin": {"type": "hres/lua", "config": [
                {"name": "path", "value": script},
                {"name": "helper", "value": helper},
                {"name": "client_config", "value": str(Path(config).resolve())},
            ]},
            "layers": [{"layer_name": name, "nodes": [nodes], "count": count}],
        })
    if not resources or count <= 0 or not nodes or not partition:
        raise ValueError("resources, nodes, partition and positive count are required")
    lua = "return {\n resources = {\n"
    for name, service in sorted(resources.items()):
        lua += f"  [{json.dumps(name)}] = {json.dumps(service)},\n"
    lua += " },\n partitions = {\n [" + json.dumps(partition) + "] = {allowed = {\n"
    for name in sorted(resources):
        lua += f"  [{json.dumps(name)}] = true,\n"
    lua += " }},\n },\n}\n"
    return lua, yaml.safe_dump(yaml_resources, sort_keys=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--nodes", required=True)
    parser.add_argument("--partition", required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--script", default="/etc/slurm/hres_qfw.lua")
    parser.add_argument("--helper", default="/usr/libexec/qfw-slurm/qfw-slurm-hres")
    parser.add_argument("--lua-output", required=True)
    parser.add_argument("--yaml-output", required=True)
    args = parser.parse_args()
    lua, resources = generate(args.config, args.nodes, args.partition,
                              args.count, args.script, args.helper)
    Path(args.lua_output).write_text(lua)
    Path(args.yaml_output).write_text(resources)


if __name__ == "__main__":
    main()
