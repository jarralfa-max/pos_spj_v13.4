"""Settings and configuration module commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from backend.application.commands.base_command import BaseCommand


@dataclass(frozen=True)
class SaveCompanyProfileCommand(BaseCommand):
    branch_id: str = ""
    name: str = ""
    fiscal_name: str = ""
    rfc: str = ""
    address: str = ""
    phone: str = ""
    email: str = ""
    logo_path: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.branch_id or "").strip():
            raise ValueError("branch_id is required")
        if not str(self.name or "").strip():
            raise ValueError("name is required")


@dataclass(frozen=True)
class SaveSystemSettingCommand(BaseCommand):
    key: str = ""
    value: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.key or "").strip():
            raise ValueError("key is required")


@dataclass(frozen=True)
class SaveSMTPSettingsCommand(BaseCommand):
    host: str = ""
    port: int = 0
    username: str = ""
    password: str = ""
    use_tls: bool = True
    from_email: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.host or "").strip():
            raise ValueError("host is required")


@dataclass(frozen=True)
class SaveHappyHourRuleCommand(BaseCommand):
    rule_id: str = ""
    name: str = ""
    start_time: str = ""
    end_time: str = ""
    discount_percent: float = 0.0
    days_of_week: tuple[int, ...] = field(default_factory=tuple)
    active: bool = True

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.name or "").strip():
            raise ValueError("name is required")
        if float(self.discount_percent or 0.0) <= 0:
            raise ValueError("discount_percent must be greater than zero")


@dataclass(frozen=True)
class SaveUserCommand(BaseCommand):
    user_id: str = ""
    username: str = ""
    full_name: str = ""
    email: str = ""
    role: str = ""
    role_id: str = ""
    employee_id: str = ""
    active: bool = True
    #: En claro (SDLC-SEC-001): el caso de uso aplica la política y hashea.
    #: Vacío al editar = no cambiar la contraseña.
    password: str = field(default="", repr=False)

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.username or "").strip():
            raise ValueError("username is required")
        if not str(self.role or self.role_id or "").strip():
            raise ValueError("role is required")


@dataclass(frozen=True)
class SaveRoleCommand(BaseCommand):
    role_id: str = ""
    name: str = ""
    description: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.name or "").strip():
            raise ValueError("name is required")


@dataclass(frozen=True)
class SetUserActiveCommand(BaseCommand):
    user_id: str = ""
    active: bool = True

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.user_id or "").strip():
            raise ValueError("user_id is required")


@dataclass(frozen=True)
class SetInstallationBranchCommand(BaseCommand):
    branch_id: str = ""
    #: Estación que pide el cambio; viaja a la auditoría (SDLC-ARQ-TERM-002).
    workstation_id: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.branch_id or "").strip():
            raise ValueError("branch_id is required")


@dataclass(frozen=True)
class SetHappyHourRuleActiveCommand(BaseCommand):
    rule_id: str = ""
    active: bool = True

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.rule_id or "").strip():
            raise ValueError("rule_id is required")


@dataclass(frozen=True)
class SaveRolePermissionsCommand(BaseCommand):
    role_id: str = ""
    permissions: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.role_id or "").strip():
            raise ValueError("role_id is required")


@dataclass(frozen=True)
class SaveUserPermissionsCommand(BaseCommand):
    """`permissions`: `{"module", "action", "state"}` con state INHERIT, GRANT o
    DENY. `target_user_id` es el usuario editado; `user_id` es quien actúa.
    `scope_branch_id` vacío = excepción en todas las sucursales; con valor, sólo
    en esa sucursal (auditoría de permisos 968e0bc, PER-08)."""

    target_user_id: str = ""
    permissions: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)
    scope_branch_id: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.target_user_id or "").strip():
            raise ValueError("target_user_id is required")


@dataclass(frozen=True)
class ExecuteMonthlyClosingCommand(BaseCommand):
    period: str = ""
    branch_id: str = ""
    notes: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.period or "").strip():
            raise ValueError("period is required")
        if not str(self.branch_id or "").strip():
            raise ValueError("branch_id is required")


@dataclass(frozen=True)
class SavePaymentProviderSettingsCommand(BaseCommand):
    access_token: str = ""
    webhook_url: str = ""
    return_url: str = ""

    def validate_context(self) -> None:
        super().validate_context()
        if not str(self.access_token or "").strip():
            raise ValueError("access_token is required")
