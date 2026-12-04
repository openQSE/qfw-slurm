from __future__ import annotations

import dataclasses
import logging
import os

from .config import ConfigurationError, GatewayConfig, load_config
from .server import GatewayServer
from .slurm_verifier import SlurmVerifier


LOG = logging.getLogger(__name__)

RESTART_FIELDS = frozenset(
    {
        "listen_host",
        "listen_port",
        "cluster_name",
        "journal_path",
        "qfw_activation",
        "qfw_venv",
        "qfw_site_config",
        "connect_timeout_seconds",
    }
)


def changed_fields(current: GatewayConfig, candidate: GatewayConfig) -> list[str]:
    return sorted(
        field.name
        for field in dataclasses.fields(GatewayConfig)
        if getattr(current, field.name) != getattr(candidate, field.name)
    )


def reload_config(
    path: str | os.PathLike[str],
    server: GatewayServer,
    verifier: SlurmVerifier,
    *,
    validate_permissions: bool = True,
) -> dict:
    try:
        candidate = load_config(path, validate_permissions=validate_permissions)
    except ConfigurationError as error:
        LOG.error("gateway configuration not reloaded: %s", error)
        return {"applied": False, "changed": [], "restart_required": [],
                "error": str(error)}
    changed = changed_fields(server.config, candidate)
    restart_required = sorted(set(changed) & RESTART_FIELDS)
    applied = not restart_required
    if applied:
        server.config = candidate
        verifier.command = candidate.slurm_command
        verifier.trusted_sender_uids = candidate.accepted_uids
        LOG.info("gateway configuration reloaded: changed=%s", changed)
    else:
        LOG.warning(
            "gateway configuration not reloaded: %s need a restart",
            ", ".join(restart_required),
        )
    return {"applied": applied, "changed": changed,
            "restart_required": restart_required}
