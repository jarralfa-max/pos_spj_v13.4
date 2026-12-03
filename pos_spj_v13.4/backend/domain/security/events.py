"""Eventos de la réplica de seguridad (SDLC-SYNC-006).

Viajan por `security_outbox` sólo hacia el servidor central: ningún consumidor
local los escucha (`REPLICATION_ONLY_OUTBOXES`).
"""

from __future__ import annotations


class SecurityEvents:
    USER_SNAPSHOT = "SECURITY_USER_SNAPSHOT"
    ROLE_SNAPSHOT = "SECURITY_ROLE_SNAPSHOT"
    ROLE_ASSIGNMENT_SNAPSHOT = "SECURITY_ROLE_ASSIGNMENT_SNAPSHOT"


__all__ = ["SecurityEvents"]
