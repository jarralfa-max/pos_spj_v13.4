"""SDLC-SEC-003 — alcance por sucursal en Compras y RRHH falla CERRADO.

`require_branch` retornaba sin comprobar nada si el verificador no implementaba
`can_access_branch`: cualquier verificador nuevo (o una composición que olvide
el de la sesión) concedía TODAS las sucursales. Ausencia de capacidad = denegar.
"""
from __future__ import annotations

import pytest

from backend.application.hr.session_authorization import (
    AllowAllHRPermissionCheckerForTests,
    DenyAllHRPermissionCheckerForTests,
)
from backend.application.procurement.authorization import (
    PurchaseAuthorizationPolicy,
    PurchasePermissionDeniedError,
)
from backend.domain.hr.policies.authorization_policy import (
    AuthorizationPolicy as HRAuthorizationPolicy,
    PermissionDeniedError as HRPermissionDeniedError,
)


class _SoloPermisos:
    """Verificador que concede permisos pero no sabe de sucursales."""

    def has_permission(self, user_id, code):
        return True


class _ConAlcance(_SoloPermisos):
    def __init__(self, permitidas):
        self._permitidas = set(permitidas)

    def can_access_branch(self, user_id, branch_id):
        return branch_id in self._permitidas


def test_compras_sin_capacidad_de_alcance_deniega():
    with pytest.raises(PurchasePermissionDeniedError):
        PurchaseAuthorizationPolicy(_SoloPermisos()).require_branch("u1", "B1")


def test_compras_sin_verificador_deniega():
    with pytest.raises(PurchasePermissionDeniedError):
        PurchaseAuthorizationPolicy().require_branch("u1", "B1")


def test_compras_con_alcance_respeta_la_sucursal():
    policy = PurchaseAuthorizationPolicy(_ConAlcance({"B1"}))
    policy.require_branch("u1", "B1")
    with pytest.raises(PurchasePermissionDeniedError):
        policy.require_branch("u1", "B2")


def test_rrhh_sin_capacidad_de_alcance_deniega():
    policy = HRAuthorizationPolicy(_SoloPermisos())
    with pytest.raises(HRPermissionDeniedError):
        policy.require_branch("u1", "B1")
    assert policy.can_access_branch("u1", "B1") is False


def test_rrhh_sin_verificador_deniega():
    with pytest.raises(HRPermissionDeniedError):
        HRAuthorizationPolicy().require_branch("u1", "B1")


def test_rrhh_con_alcance_respeta_la_sucursal():
    policy = HRAuthorizationPolicy(_ConAlcance({"B1"}))
    policy.require_branch("u1", "B1")
    with pytest.raises(HRPermissionDeniedError):
        policy.require_branch("u1", "B2")


def test_dobles_de_rrhh_declaran_su_alcance():
    HRAuthorizationPolicy(AllowAllHRPermissionCheckerForTests()).require_branch("u1", "B1")
    with pytest.raises(HRPermissionDeniedError):
        HRAuthorizationPolicy(DenyAllHRPermissionCheckerForTests()).require_branch("u1", "B1")
