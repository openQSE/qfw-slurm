from __future__ import annotations

from qfw_slurm_gateway.config import load_config
from qfw_slurm_gateway.reload import reload_config
from qfw_slurm_gateway.server import GatewayServer
from qfw_slurm_gateway.slurm_verifier import SlurmVerifier


CONFIG = """
listen:
  host: 127.0.0.1
  port: 18095
  request-timeout-seconds: 120
authentication:
  mechanism: munge
  accepted-uids: [0]
  expected-plugin-name: spank_quantum
slurm:
  cluster-name: qfw-cluster
  command: scontrol
qfw:
  activation: /opt/openqse/qfw/bin/qfw-activate
  venv: /opt/openqse/qfw-venv
  site-config: /etc/openqse/qfw/site.yaml
journal:
  path: /var/lib/qfw-slurm-gateway/reservations.sqlite3
"""


def _running_gateway(path):
    path.write_text(CONFIG, encoding="utf-8")
    config = load_config(path, validate_permissions=False)
    verifier = SlurmVerifier(
        config.cluster_name,
        config.slurm_command,
        config.connect_timeout_seconds,
        config.accepted_uids,
    )
    return GatewayServer(config, service=None, authenticator=object()), verifier


def _reload(path, server, verifier, old, new):
    path.write_text(CONFIG.replace(old, new), encoding="utf-8")
    return reload_config(path, server, verifier, validate_permissions=False)


def test_reload_applies_new_accepted_uids(tmp_path) -> None:
    path = tmp_path / "gateway.yaml"
    server, verifier = _running_gateway(path)
    result = _reload(
        path, server, verifier, "accepted-uids: [0]", "accepted-uids: [0, 990]"
    )
    assert result["applied"]
    assert result["changed"] == ["accepted_uids"]
    assert server.config.accepted_uids == {0, 990}
    assert verifier.trusted_sender_uids == {0, 990}


def test_reload_applies_a_new_timeout_and_slurm_command(tmp_path) -> None:
    path = tmp_path / "gateway.yaml"
    server, verifier = _running_gateway(path)
    path.write_text(
        CONFIG.replace("request-timeout-seconds: 120", "request-timeout-seconds: 30")
        .replace("command: scontrol", "command: /usr/local/bin/scontrol"),
        encoding="utf-8",
    )
    result = reload_config(path, server, verifier, validate_permissions=False)
    assert result["changed"] == ["request_timeout_seconds", "slurm_command"]
    assert server.config.request_timeout_seconds == 30
    assert verifier.command == "/usr/local/bin/scontrol"


def test_reload_refuses_a_port_change(tmp_path) -> None:
    path = tmp_path / "gateway.yaml"
    server, verifier = _running_gateway(path)
    path.write_text(
        CONFIG.replace("port: 18095", "port: 18096").replace(
            "accepted-uids: [0]", "accepted-uids: [0, 990]"
        ),
        encoding="utf-8",
    )
    result = reload_config(path, server, verifier, validate_permissions=False)
    assert not result["applied"]
    assert result["restart_required"] == ["listen_port"]
    assert server.config.listen_port == 18095
    assert server.config.accepted_uids == {0}
    assert verifier.trusted_sender_uids == {0}


def test_reload_refuses_a_bad_file(tmp_path) -> None:
    path = tmp_path / "gateway.yaml"
    server, verifier = _running_gateway(path)
    before = server.config
    result = _reload(path, server, verifier, "mechanism: munge", "mechanism: none")
    assert not result["applied"]
    assert "must be 'munge'" in result["error"]
    assert server.config is before


def test_reload_with_nothing_changed_applies_nothing_new(tmp_path) -> None:
    path = tmp_path / "gateway.yaml"
    server, verifier = _running_gateway(path)
    result = reload_config(path, server, verifier, validate_permissions=False)
    assert result == {"applied": True, "changed": [], "restart_required": []}
