"""Tests para ProductMatcher, IntentParser y CatalogEntityExtractor.

SDLC-WA-048: venía de `pos_spj_v13.4/tests/test_wa_parser.py` (y de
`tests/test_remediacion_c_wa_uuid.py`), fuera de CI y sembrando la tabla legacy
`productos` con ids enteros: el matcher lee el maestro canónico desde PROD-22, así
que esas pruebas fallaban con "no such table: products" y no certificaban nada.
Ahora el catálogo se crea con el DDL real de Productos, Precios e Inventario
(`backend/infrastructure/db/schema/*`) y con ids UUIDv7.
"""
import asyncio
import sqlite3
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from backend.shared.ids import new_uuid

BRANCH = new_uuid()
OTHER_BRANCH = new_uuid()
PECHUGA = new_uuid()
PIERNA = new_uuid()
CHULETA = new_uuid()
COSTILLA = new_uuid()


def _catalog_db():
    """Catálogo canónico: el mismo DDL que crean las migraciones del ERP."""
    from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
    from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema
    from backend.infrastructure.db.schema.products_schema import create_products_schema

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_products_schema(conn)
    create_pricing_schema(conn)
    create_inventory_schema(conn)

    kg = new_uuid()
    conn.execute("INSERT INTO units_of_measure(id, code, name, dimension) VALUES (?,?,?,?)",
                 (kg, "kg", "Kilogramo", "MASS"))
    categorias = {}
    for nombre in ("Carne", "Cerdo", "Res"):
        categorias[nombre] = new_uuid()
        conn.execute("INSERT INTO product_categories(id, code, name) VALUES (?,?,?)",
                     (categorias[nombre], nombre.upper(), nombre))
    lista = new_uuid()
    conn.execute("INSERT INTO price_list(id, code, name, kind, status) VALUES (?,?,?,?,?)",
                 (lista, "BASE", "Lista base", "BASE", "ACTIVE"))
    for pid, codigo, nombre, precio, categoria in (
        (PECHUGA, "PEC", "Pechuga de Pollo", "95.00", "Carne"),
        (PIERNA, "PIE", "Pierna de Pollo", "75.00", "Carne"),
        (CHULETA, "CHU", "Chuleta de Cerdo", "85.00", "Cerdo"),
        (COSTILLA, "COS", "Costilla de Res", "120.00", "Res"),
    ):
        conn.execute(
            "INSERT INTO products(id, code, name, product_type, base_unit_id, category_id, "
            "lifecycle_status, sellable, internal_only) VALUES (?,?,?,?,?,?,?,?,?)",
            (pid, codigo, nombre, "SIMPLE", kg, categorias[categoria], "ACTIVE", 1, 0))
        conn.execute(
            "INSERT INTO product_price(id, price_list_id, product_id, sale_price, branch_id) "
            "VALUES (?,?,?,?,?)", (new_uuid(), lista, pid, precio, ""))
    conn.execute(
        "INSERT INTO inventory_balances(id, product_id, branch_id, warehouse_id, quantity, "
        "reserved_quantity, inventory_status, updated_at) VALUES (?,?,?,?,?,?,?,datetime('now'))",
        (new_uuid(), PECHUGA, BRANCH, new_uuid(), "12.5", "0", "AVAILABLE"))
    conn.commit()
    return conn


@pytest.fixture
def matcher_db():
    conn = _catalog_db()
    yield conn
    conn.close()


@pytest.fixture
def matcher(matcher_db):
    from whatsapp_service.parser.product_matcher import ProductMatcher
    # REGLA CERO: sucursal_id es UUIDv7 (str).
    return ProductMatcher(matcher_db, sucursal_id=BRANCH)


# ── ProductMatcher Tests ──────────────────────────────────────────────────────

class TestProductMatcher:

    def test_exact_match_returns_product(self, matcher):
        result = matcher.match_single("Pechuga de Pollo")
        assert result is not None
        assert result["nombre"] == "Pechuga de Pollo"

    def test_substring_match(self, matcher):
        result = matcher.match_single("Pechuga")
        assert result is not None
        assert "Pechuga" in result["nombre"]

    def test_fuzzy_match_typo(self, matcher):
        result = matcher.match_single("pierna")
        assert result is not None
        assert "Pierna" in result["nombre"]

    def test_no_match_returns_none(self, matcher):
        result = matcher.match_single("xyzabcdef123")
        assert result is None

    def test_search_returns_multiple(self, matcher):
        results = matcher.search("Pollo", max_results=5)
        assert len(results) >= 2

    def test_reload_preserves_cache(self, matcher):
        before = len(matcher._cache)
        matcher.reload()
        assert len(matcher._cache) == before

    def test_set_sucursal_triggers_reload(self, matcher):
        # Identidad UUIDv7 (str), no int (REGLA CERO).
        matcher.set_sucursal(OTHER_BRANCH)
        assert matcher.sucursal_id == OTHER_BRANCH
        assert matcher.get_by_id(PECHUGA)["stock"] == Decimal("0")
        matcher.set_sucursal(BRANCH)
        assert matcher.get_by_id(PECHUGA)["stock"] == Decimal("12.5")

    def test_get_categories_returns_distinct(self, matcher):
        cats = matcher.get_categories()
        assert len(cats) == len(set(cats))

    def test_catalog_loads_uuid_ids_and_decimal_prices(self, matcher):
        assert len(matcher._cache) == 4
        assert all(isinstance(p["id"], str) for p in matcher._cache)
        pechuga = matcher.get_by_id(PECHUGA)
        assert pechuga["nombre"] == "Pechuga de Pollo"
        assert pechuga["precio"] == Decimal("95.00")
        assert matcher.get_by_id("no-existe") is None

    def test_get_by_category_filters_correctly(self, matcher):
        carne = matcher.get_by_category("Carne")
        names = [p["nombre"] for p in carne]
        assert "Pechuga de Pollo" in names
        assert "Chuleta de Cerdo" not in names


# ── IntentParser Tests ────────────────────────────────────────────────────────

def _make_msg(msg_type="text", text="", interactive_id="", interactive_title=""):
    from datetime import datetime
    from whatsapp_service.models.message import IncomingMessage, MessageType
    return IncomingMessage(
        message_id="test-id",
        from_number="5551234567",
        phone_number_id="12345",
        timestamp=datetime.now(),
        type=MessageType(msg_type),
        text=text,
        interactive_id=interactive_id,
        interactive_title=interactive_title,
    )


@pytest.fixture
def parser(matcher):
    from whatsapp_service.parser.intent_parser import IntentParser

    p = IntentParser.__new__(IntentParser)
    p.matcher = matcher
    p.llm = MagicMock()
    return p


class TestIntentParser:

    def test_parse_interactive_button_menu(self, parser):
        msg = _make_msg("interactive", interactive_id="menu_pedido", interactive_title="Pedido")
        result = parser._parse_interactive(msg)
        assert result.intent == "menu_action"
        assert result.confidence == 1.0
        assert result.source == "button"

    def test_parse_interactive_button_cat(self, parser):
        msg = _make_msg("interactive", interactive_id="cat_carne", interactive_title="Carne")
        result = parser._parse_interactive(msg)
        assert result.intent == "select_category"
        assert result.action_id == "cat_carne"

    def test_parse_interactive_button_prod(self, parser):
        msg = _make_msg("interactive", interactive_id="prod_1", interactive_title="Pechuga")
        result = parser._parse_interactive(msg)
        assert result.intent == "select_product"

    def test_parse_interactive_confirm(self, parser):
        msg = _make_msg("interactive", interactive_id="confirm_ok")
        result = parser._parse_interactive(msg)
        assert result.intent == "confirm"

    def test_parse_interactive_cancel(self, parser):
        msg = _make_msg("interactive", interactive_id="cancel_x")
        result = parser._parse_interactive(msg)
        assert result.intent == "cancel"

    def test_parse_regex_returns_result_object(self, parser):
        result = parser._parse_regex("hola")
        assert result is not None
        assert result.source == "regex"
        assert isinstance(result.confidence, Decimal)

    def test_parse_regex_unknown_for_gibberish(self, parser):
        result = parser._parse_regex("asdfjklqwerty12345xyz")
        assert result.intent == "unknown" or result.confidence < 0.8

    def test_parse_regex_extracts_number(self, parser):
        # El número sólo se toma de una respuesta que ES una cantidad ("3",
        # "2.5 kg"); en una frase la cantidad va con el producto mencionado.
        # (Antes la aserción pasaba con cualquier float, también 0.0.)
        assert parser._parse_regex("3").number == Decimal("3")
        assert parser._parse_regex("2.5 kg").number == Decimal("2.5")
        assert parser._parse_regex("quiero 3 kilos").number == Decimal("0")

    def test_parse_unsupported_type_returns_unknown(self, parser):
        result = asyncio.run(parser.parse(_make_msg("image")))
        assert result.intent == "unknown"
        assert result.source == "fallback"

    def test_button_confidence_is_1(self, parser):
        msg = _make_msg("interactive", interactive_id="menu_start")
        result = parser._parse_interactive(msg)
        assert result.confidence == 1.0

    def test_action_id_preserved_in_result(self, parser):
        msg = _make_msg("interactive", interactive_id="prod_5", interactive_title="Test")
        result = parser._parse_interactive(msg)
        assert result.action_id == "prod_5"


# ── CatalogEntityExtractor con ids UUIDv7 (venía de test_remediacion_c_wa_uuid) ──

def test_extractor_reconoce_productos_con_id_uuid(matcher):
    """El bug insignia: con IDs UUID el extractor no reconocía nada."""
    from whatsapp_service.ai.catalog_entity_extractor import CatalogEntityExtractor

    entidades = CatalogEntityExtractor(matcher).extract_products("quiero 2 kg de pechuga de pollo")
    assert PECHUGA in {str(e.get("id")) for e in entidades}


def test_extractor_no_lanza_con_uuid(matcher):
    from whatsapp_service.ai.catalog_entity_extractor import CatalogEntityExtractor

    CatalogEntityExtractor(matcher).extract_products("dame costilla de res y pechuga de pollo")
