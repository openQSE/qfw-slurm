import configparser

import pytest
import yaml

from qfw_slurm_gateway.resources import generate


def test_site_mapping_generates_exact_per_qpu_resources(tmp_path):
    path = tmp_path / "plugin.conf"
    path.write_text('[gateway]\nhost=controller\n[resource "a"]\nservice_id=service-a\n'
                    '[resource "fake-iqm"]\nservice_id=service-b\n')
    lua, document = generate(path, "nodes[1-2]", "normal", 3,
                             "/etc/slurm/hres_qfw.lua", "/usr/libexec/qfw-slurm/qfw-slurm-hres")
    resources = yaml.safe_load(document)
    assert [item["resource"] for item in resources] == ["qpu_a", "qpu_fake_iqm"]
    assert all(item["mode"] == "MODE_1" for item in resources)
    assert all(item["layers"][0]["count"] == 3 for item in resources)
    assert '["fake-iqm"] = "service-b"' in lua


def test_colliding_resource_names_are_rejected(tmp_path):
    path = tmp_path / "plugin.conf"
    path.write_text('[resource "a-b"]\nservice_id=a\n[resource "a_b"]\nservice_id=b\n')
    with pytest.raises(ValueError, match="collide"):
        generate(path, "node1", "normal", 1, "/script", "/helper")
