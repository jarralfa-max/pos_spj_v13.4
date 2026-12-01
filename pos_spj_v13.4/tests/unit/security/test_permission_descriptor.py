"""SDLC-ARQ-PERM-005 — módulo, acción, recurso, ámbito y condiciones.

El permiso sigue siendo `MODULO.accion` (compatibilidad); el descriptor lo lee
en las cinco dimensiones y el catálogo lo publica como contrato consultable.
"""
from __future__ import annotations

import pytest

from backend.security.permissions import descriptor as d
from backend.security.permissions.codes import is_granted, normalize_permission


@pytest.mark.parametrize("code, module, action, resource, scope", [
    ("CAJA.ver.todas_sucursales", "CAJA", "ver", None, d.ALL_BRANCHES),
    ("INVENTARIO.ver.sucursal_propia", "INVENTARIO", "ver", None, d.BRANCH),
    ("COMPRAS.ver.sucursales_asignadas", "COMPRAS", "ver", None, d.ASSIGNED_BRANCHES),
    ("CRM.leads.ver.propia", "CRM", "ver", "leads", d.OWN),
    ("ACTIVOS.ver.empresa", "ACTIVOS", "ver", None, d.COMPANY),
    ("CLIENTES.buscar.global", "CLIENTES", "buscar", None, d.GLOBAL),
    ("CONFIGURACION.sucursal.ver", "CONFIGURACION", "ver", "sucursal", None),
    ("CONFIGURACION.valor.aprobar", "CONFIGURACION", "aprobar", "valor", None),
    ("CLIENTES.credito.limite.editar", "CLIENTES", "editar", "credito.limite", None),
    ("POS.ver", "POS", "ver", None, None),
    ("INTELIGENCIA_BI.busqueda_global", "INTELIGENCIA_BI", "busqueda_global", None, d.GLOBAL),
])
def test_descompone_el_codigo(code, module, action, resource, scope):
    desc = d.describe_permission(code)
    assert (desc.module, desc.action, desc.resource, desc.scope) == (
        module, action, resource, scope)


def test_el_codigo_original_se_conserva_y_sigue_concediendose():
    desc = d.describe_permission("caja.VER.todas_sucursales")
    assert desc.code == "CAJA.ver.todas_sucursales"
    assert is_granted({normalize_permission(desc.code)}, "CAJA.ver.todas_sucursales")


def test_codigo_plano_sin_modulo_se_rechaza():
    with pytest.raises(ValueError):
        d.describe_permission("TRANSFERS_APPROVE")


def test_catalogo_consultable_cubre_todo_el_vocabulario():
    from backend.application.security.permission_catalog import (
        CANONICAL_MODULE_PERMISSIONS, catalog_entries,
    )
    entries = catalog_entries()
    codes = {e.code for e in entries}
    esperados = {f"{m}.{a}" for m, acts in CANONICAL_MODULE_PERMISSIONS.items() for a in acts}
    assert codes == esperados
    assert len(entries) == len(codes)  # sin duplicados


def test_condiciones_declaradas_se_adjuntan():
    from backend.application.security.permission_catalog import (
        PERMISSION_CONDITIONS, catalog_entries,
    )
    por_codigo = {e.code: e for e in catalog_entries()}
    caja = por_codigo["CAJA.movimiento.autorizar_exceso"]
    assert [c.source for c in caja.conditions] == ["cash_operation_limits"]
    compras = por_codigo["COMPRAS.limite.sobrescribir"]
    assert [c.source for c in compras.conditions] == ["user_purchase_limits"]
    # Toda condición declarada apunta a un permiso que existe en el catálogo.
    assert set(PERMISSION_CONDITIONS) <= set(por_codigo)
    # Un permiso sin condición declarada no inventa ninguna.
    assert por_codigo["POS.ver"].conditions == ()


def test_catalogo_filtra_por_modulo():
    from backend.application.security.permission_catalog import catalog_entries
    caja = catalog_entries(module="caja")
    assert caja and all(e.module == "CAJA" for e in caja)
