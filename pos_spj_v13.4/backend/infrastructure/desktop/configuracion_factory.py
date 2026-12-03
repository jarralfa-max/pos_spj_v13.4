"""Repositorios SQLite de Configuración para la composición de escritorio (SDLC-CORE-003).

Antes `configuracion_routes.py` (UI) importaba e instanciaba siete clases
`Sqlite*`/`*UnitOfWork`. La UI recibe ahora este paquete ya construido: la
dependencia de infraestructura vive aquí, en la raíz de composición.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from backend.application.security.security_change_publisher import SecurityChangePublisher
from backend.infrastructure.db.repositories.replication.conflict_unit_of_work import (
    ReplicationConflictUnitOfWork,
)
from backend.infrastructure.db.repositories.security.grant_version_repository import (
    SqliteGrantVersionRepository,
)
from backend.infrastructure.db.repositories.settings.audit_log_repository import (
    SqliteAuditLogRepository,
)
from backend.infrastructure.db.repositories.settings.configuracion_security_repositories import (
    ConfiguracionAuditLogRepository,
)
from backend.infrastructure.db.repositories.settings.installation_branch_repository import (
    SqliteInstallationBranchRepository,
)
from backend.infrastructure.db.repositories.settings.installation_branch_unit_of_work import (
    InstallationBranchUnitOfWork,
)
from backend.infrastructure.db.repositories.settings.user_directory_repository import (
    SqliteUserDirectoryRepository,
)


@dataclass(frozen=True)
class ConfiguracionRepositories:
    user_directory: SqliteUserDirectoryRepository
    audit_log: SqliteAuditLogRepository
    configuracion_audit_log: ConfiguracionAuditLogRepository
    installation_branch: SqliteInstallationBranchRepository
    grant_versions: Callable[[], SqliteGrantVersionRepository]
    installation_branch_uow: Callable[[], InstallationBranchUnitOfWork]
    replication_conflict_uow: Callable[[], ReplicationConflictUnitOfWork]
    #: SDLC-SYNC-006: foto de seguridad hacia el central, misma transacción.
    security_publisher: SecurityChangePublisher


def build_configuracion_repositories(connection) -> ConfiguracionRepositories:
    return ConfiguracionRepositories(
        user_directory=SqliteUserDirectoryRepository(connection),
        audit_log=SqliteAuditLogRepository(connection),
        configuracion_audit_log=ConfiguracionAuditLogRepository(connection),
        installation_branch=SqliteInstallationBranchRepository(connection),
        grant_versions=lambda: SqliteGrantVersionRepository(connection),
        installation_branch_uow=lambda: InstallationBranchUnitOfWork(connection),
        replication_conflict_uow=lambda: ReplicationConflictUnitOfWork(connection),
        security_publisher=SecurityChangePublisher(connection),
    )
