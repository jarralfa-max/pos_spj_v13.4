"""SDLC-PRICE-001 — cambiar UN precio de una lista aprobada sin duplicarla.

Antes la única salida era duplicar la lista completa y editar la copia
(`product_prices_page._edit`), y el esquema sólo admitía una fila por
lista/producto/sucursal. Ahora «Cambiar precio» crea una REVISIÓN de esa línea
(vigencia, motivo, autor, aprobador y mínimo) sin reescribir la fila original,
y la consulta canónica elige la revisión vigente.

Decisiones del responsable (2026-11-02): basta el permiso de editar precio (no
hace falta segundo usuario) y sí se puede programar una vigencia futura.
"""

import sqlite3
from decimal import Decimal

import pytest

from backend.application.pricing.queries.product_price_query_service import (
    ProductPriceQueryService,
)
from backend.application.pricing.use_cases import ReviseProductPriceUseCase
from backend.domain.pricing.entities.price_list import PriceList
from backend.domain.pricing.entities.product_price import ProductPrice
from backend.domain.pricing.enums import PriceListKind
from backend.domain.pricing.value_objects.money import Money
from backend.infrastructure.db.repositories.pricing.pricing_repository import (
    PricingRepository,
)
from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema
from backend.shared.ids import new_uuid
from tests.integration.pricing.test_pricing_write_layer import _auth, _Concede, _Session
from backend.application.pricing.authorization.policy import PricingAuthorizationPolicy
from backend.application.pricing.permissions import PricingPermissions


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_pricing_schema(c)
    c.commit()
    yield c
    c.close()


def _m(v):
    return Money(Decimal(str(v)))


def _linea_activa(conn, *, precio="100", minimo="80", branch_id=None):
    repo = PricingRepository(conn)
    pl = PriceList(code="BASE", name="Base", kind=PriceListKind.BASE)
    pl.submit(); pl.approve(approved_by_user_id="mgr"); pl.activate()
    repo.save_list(pl)
    pp = ProductPrice(price_list_id=pl.id, product_id="p1", sale_price=_m(precio),
                      min_price=_m(minimo) if minimo else None, branch_id=branch_id)
    repo.save_price(pp)
    conn.commit()
    return pl, pp


def _revisar(conn, pp, *, precio="120", minimo=None, desde="2026-12-01", hasta=None,
             motivo="Ajuste de proveedor", actor="u1", granted=True):
    return ReviseProductPriceUseCase(_auth(_Session(user_id=actor, granted=granted))).execute(
        conn, actor_user_id=actor, product_price_id=pp.id, sale_price=precio,
        min_price=minimo, effective_from=desde, effective_to=hasta, reason=motivo,
        operation_id=new_uuid())


def _precio(conn, dia, branch_id=None):
    return ProductPriceQueryService(conn).get_sale_price(
        "p1", branch_id=branch_id, on_date=dia).price.amount


def test_cambiar_precio_de_lista_activa_crea_revision_y_no_reescribe_la_linea(conn):
    _pl, pp = _linea_activa(conn)
    r = _revisar(conn, pp, precio="120", minimo="90")
    assert r.success, r.message
    fila = PricingRepository(conn).get_price_by_id(pp.id)
    assert fila.sale_price.amount == Decimal("100")          # histórico intacto
    rev = conn.execute("SELECT * FROM product_price_revision").fetchone()
    assert rev["product_price_id"] == pp.id
    assert rev["reason"] == "Ajuste de proveedor"
    assert rev["created_by_user_id"] == "u1"
    assert rev["approved_by_user_id"] == "u1"                # basta editar precio
    assert Decimal(rev["sale_price"]) == 120 and Decimal(rev["min_price"]) == 90


def test_la_consulta_canonica_elige_la_revision_vigente(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="120", desde="2026-12-01").success
    assert _precio(conn, "2026-11-30") == Decimal("100")     # antes: la línea
    assert _precio(conn, "2026-12-01") == Decimal("120")
    assert _precio(conn, "2027-06-01") == Decimal("120")


def test_revision_futura_permitida_y_el_minimo_de_la_revision_rige(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="150", minimo="140", desde="2030-01-01").success
    r = ProductPriceQueryService(conn).get_sale_price("p1", on_date="2030-01-02")
    assert r.price.amount == Decimal("150") and r.min_price.amount == Decimal("140")
    assert _precio(conn, "2029-12-31") == Decimal("100")


def test_traslape_entre_revisiones_acotadas_se_rechaza(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="90", desde="2026-12-01", hasta="2026-12-10").success
    r = _revisar(conn, pp, precio="95", desde="2026-12-05", hasta="2026-12-20")
    assert not r.success and r.error_code == "OVERLAP"
    assert conn.execute("SELECT COUNT(*) FROM product_price_revision").fetchone()[0] == 1


def test_misma_fecha_de_inicio_se_rechaza(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="120", desde="2026-12-01").success
    r = _revisar(conn, pp, precio="130", desde="2026-12-01")
    assert not r.success and r.error_code == "OVERLAP"


def test_revision_abierta_se_sustituye_por_una_posterior_sin_reescribirla(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="120", desde="2026-12-01").success
    assert _revisar(conn, pp, precio="130", desde="2027-01-01").success
    assert _precio(conn, "2026-12-15") == Decimal("120")
    assert _precio(conn, "2027-01-15") == Decimal("130")
    hasta = [r[0] for r in conn.execute("SELECT effective_to FROM product_price_revision")]
    assert hasta == [None, None]


def test_precio_temporal_sobre_uno_abierto_y_luego_vuelve(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="120", desde="2026-12-01").success
    assert _revisar(conn, pp, precio="99", desde="2026-12-10", hasta="2026-12-12").success
    assert _precio(conn, "2026-12-11") == Decimal("99")
    assert _precio(conn, "2026-12-13") == Decimal("120")


def test_una_revision_abierta_no_puede_cortar_un_precio_temporal(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="99", desde="2026-12-10", hasta="2026-12-20").success
    r = _revisar(conn, pp, precio="120", desde="2026-12-15")
    assert not r.success and r.error_code == "OVERLAP"


def test_motivo_obligatorio(conn):
    _pl, pp = _linea_activa(conn)
    r = _revisar(conn, pp, motivo="  ")
    assert not r.success and r.error_code == "VALIDATION"


def test_sin_permiso_de_editar_precio_se_niega(conn):
    _pl, pp = _linea_activa(conn)
    r = _revisar(conn, pp, granted=False)
    assert not r.success and r.error_code == "PERMISSION_DENIED"


def test_revision_de_sucursal_exige_permiso_de_sucursal(conn):
    _pl, pp = _linea_activa(conn, branch_id="b1")
    solo_editar = PricingAuthorizationPolicy(_Concede(PricingPermissions.PRICE_EDIT))
    r = ReviseProductPriceUseCase(solo_editar).execute(
        conn, actor_user_id="u1", product_price_id=pp.id, sale_price="120",
        effective_from="2026-12-01", reason="x", operation_id=new_uuid())
    assert not r.success and r.error_code == "PERMISSION_DENIED"


def test_precio_bajo_su_minimo_se_rechaza(conn):
    _pl, pp = _linea_activa(conn)
    r = _revisar(conn, pp, precio="70", minimo="80")
    assert not r.success and r.error_code == "VALIDATION"


def test_lista_en_borrador_se_edita_directo_no_se_revisa(conn):
    repo = PricingRepository(conn)
    pl = PriceList(code="B2", name="Borrador", kind=PriceListKind.BASE)
    repo.save_list(pl)
    pp = ProductPrice(price_list_id=pl.id, product_id="p1", sale_price=_m(100))
    repo.save_price(pp)
    r = _revisar(conn, pp)
    assert not r.success and r.error_code == "LIST_EDITABLE"


def test_lista_inactiva_no_se_revisa(conn):
    pl, pp = _linea_activa(conn)
    pl.deactivate()
    PricingRepository(conn).save_list(pl)
    r = _revisar(conn, pp)
    assert not r.success and r.error_code == "LIST_INACTIVE"


def test_revision_deja_bitacora_y_evento(conn):
    _pl, pp = _linea_activa(conn)
    assert _revisar(conn, pp, precio="120").success
    log = conn.execute("SELECT * FROM price_change_log").fetchone()
    assert Decimal(log["old_value"]) == 100 and Decimal(log["new_value"]) == 120
    assert log["reason"] == "Ajuste de proveedor"
    assert conn.execute(
        "SELECT COUNT(*) FROM pricing_outbox WHERE event_name='PRODUCT_PRICE_CHANGED'"
    ).fetchone()[0] == 1


def test_revision_de_sucursal_no_toca_el_precio_general(conn):
    repo = PricingRepository(conn)
    pl, general = _linea_activa(conn)
    sucursal = ProductPrice(price_list_id=pl.id, product_id="p1", branch_id="b1",
                            sale_price=_m(105))
    repo.save_price(sucursal)
    assert _revisar(conn, sucursal, precio="111", desde="2026-12-01").success
    assert _precio(conn, "2026-12-02", branch_id="b1") == Decimal("111")
    assert _precio(conn, "2026-12-02", branch_id="b2") == Decimal("100")


def test_la_tarjeta_del_pos_muestra_el_precio_revisado(conn):
    """El catálogo del POS usa el MISMO criterio que el cobro: si la tarjeta
    siguiera mostrando el precio de la línea, cobraría otro distinto al visible."""
    from datetime import date

    from backend.application.sales.queries.catalog_query_service import (
        SalesCatalogQueryService,
    )
    from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
    from backend.infrastructure.db.schema.products_schema import create_products_schema
    create_products_schema(conn)
    create_inventory_schema(conn)
    conn.execute("INSERT INTO products (id, code, name, product_type, base_unit_id, "
                 "lifecycle_status) VALUES ('p1','A-1','Arrachera','SIMPLE','PZA','ACTIVE')")
    _pl, pp = _linea_activa(conn)
    hoy = date.today().isoformat()

    def _tarjeta():
        return {e.product_id: e for e in
                SalesCatalogQueryService(conn).search(branch_id="suc-1")}["p1"]

    assert _tarjeta().effective_price == Decimal("100")
    assert _revisar(conn, pp, precio="120", desde=hoy).success
    assert _tarjeta().effective_price == Decimal("120")
    assert _precio(conn, hoy) == Decimal("120")
