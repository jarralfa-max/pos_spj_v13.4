"""SDLC-ARQ-SCOPE-001 — alcance de Transferencias por almacén y ubicación.

`TransferSessionScopeChecker` recibía `warehouse_id` y `location_id` y los
ignoraba: un almacén de Chihuahua declarado como «Centro» pasaba con el alcance
de Centro, y un nodo de almacén (planta, almacén central) sin sucursal se
negaba aunque el usuario alcanzara el sitio dueño del almacén.

Ahora el nodo se resuelve a su sitio real (`storage_locations` → `warehouses`
→ `branch_id`) y ese sitio es el que se coteja con el alcance del usuario. La
sesión no interviene: el resultado no depende de la sucursal activa (§15 T3).

Mismo escenario que `test_contextual_permissions.py`: Centro, la región Norte
con Chihuahua y la Planta (unidad PRODUCTION_PLANT, sitio de operación).
"""
from __future__ import annotations

import pytest

from backend.application.transfers.authorization import TransferAuthorizationPolicy
from backend.application.transfers.permissions import TransferPermissions
from backend.application.transfers.session_scope_checker import TransferSessionScopeChecker
from backend.domain.transfers.exceptions import PermissionDeniedError
from backend.shared.ids import new_uuid
from tests.integration.security.test_contextual_permissions import (  # noqa: F401 (fixture)
    _asignar,
    _usuario,
    org,
)


def _almacen(o, sitio: str, codigo: str) -> str:
    wid = new_uuid()
    o.conn.execute(
        "INSERT INTO warehouses (id, code, name, branch_id, warehouse_type, created_at,"
        " updated_at) VALUES (?,?,?,?,?,?,?)",
        (wid, codigo, codigo, sitio, "GENERAL", "2026-01-01", "2026-01-01"))
    return wid


def _ubicacion(o, almacen: str, codigo: str) -> str:
    lid = new_uuid()
    o.conn.execute(
        "INSERT INTO storage_locations (id, warehouse_id, code, name) VALUES (?,?,?,?)",
        (lid, almacen, codigo, codigo))
    return lid


@pytest.fixture()
def red(org):  # noqa: F811
    from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
    create_inventory_schema(org.conn)
    org.alm_centro = _almacen(org, org.centro, "ALM-CEN")
    org.alm_chi = _almacen(org, org.chihuahua, "ALM-CHI")
    org.alm_planta = _almacen(org, org.planta, "ALM-PLA")
    org.ubi_chi = _ubicacion(org, org.alm_chi, "A-01")
    org.conn.commit()
    return org


class TestNodoResueltoASuSitio:
    def test_almacen_de_otra_sucursal_no_pasa_con_el_alcance_declarado(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=red.centro, warehouse_id=red.alm_chi) is False

    def test_ubicacion_de_otra_sucursal_no_pasa(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=red.centro, location_id=red.ubi_chi) is False

    def test_ubicacion_que_no_es_del_almacen_declarado_se_niega(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.dueno, branch_id=red.centro, warehouse_id=red.alm_centro,
            location_id=red.ubi_chi) is False

    def test_almacen_inexistente_falla_cerrado(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.dueno, branch_id=red.centro, warehouse_id=new_uuid()) is False

    def test_almacen_propio_pasa(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=red.centro, warehouse_id=red.alm_centro)

    def test_nodo_de_almacen_sin_sucursal_usa_el_sitio_del_almacen(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=None, warehouse_id=red.alm_centro)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=None, warehouse_id=red.alm_planta) is False

    def test_rol_en_la_planta_alcanza_su_almacen(self, red):
        _asignar(red, red.cajero, "t_gerente", "ORG_UNIT", red.planta)
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=None, warehouse_id=red.alm_planta)

    def test_solo_sucursal_sigue_igual(self, red):
        checker = TransferSessionScopeChecker(red.conn)
        assert checker.can_access_transfer_scope(user_id=red.cajero, branch_id=red.centro)
        assert checker.can_access_transfer_scope(
            user_id=red.cajero, branch_id=red.chihuahua) is False


class _Concede:
    def has_permission(self, user_id, code):
        return True


class TestT3LogisticaTransversal:
    """§15 T3: un operador de logística con la planta y la región Norte opera
    planta → Chihuahua entre almacenes, sin que su sucursal propia (Centro) ni
    la sucursal activa intervengan; fuera de su alcance, se niega."""

    def _policy(self, o):
        return TransferAuthorizationPolicy(_Concede(), TransferSessionScopeChecker(o.conn))

    def test_origen_y_destino_dentro_del_alcance(self, red):
        logistica = _usuario(red.conn, "t_cajero", red.centro)
        _asignar(red, logistica, "t_gerente", "ORG_UNIT", red.planta)
        _asignar(red, logistica, "t_gerente", "ORG_UNIT", red.norte)
        self._policy(red).require(
            user_id=logistica, permission_code=TransferPermissions.REQUEST_CREATE,
            branch_id=None, warehouse_id=red.alm_planta,
            destination_branch_id=None, destination_warehouse_id=red.alm_chi)

    def test_destino_fuera_del_alcance_se_niega(self, red):
        logistica = _usuario(red.conn, "t_cajero", red.centro)
        _asignar(red, logistica, "t_gerente", "ORG_UNIT", red.planta)
        with pytest.raises(PermissionDeniedError, match="destino"):
            self._policy(red).require(
                user_id=logistica, permission_code=TransferPermissions.REQUEST_CREATE,
                branch_id=None, warehouse_id=red.alm_planta,
                destination_branch_id=None, destination_warehouse_id=red.alm_chi)
