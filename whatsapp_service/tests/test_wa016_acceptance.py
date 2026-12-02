"""SDLC-WA-016 — criterios de aceptación del arranque por fábrica.

Cada prueba verifica un efecto real (base, log, conexiones, AST), no sólo que
el código exista. Los criterios 2, 6, 7, 11 y 12 los cubre además
`test_wa016_startup_regression.py`, fijada antes del cambio.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import hmac
import json
import logging
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from _wa_test_runtime import fake_runtime
from test_wa016_startup_regression import EXPECTED_ROUTES, _route_set
from whatsapp_service.bootstrap.application_factory import WhatsAppApplicationFactory, create_app
from whatsapp_service.bootstrap.channel_runtime import ChannelSettings
from whatsapp_service.middleware import service_auth
from whatsapp_service.middleware.service_auth import sign_request

SERVICE = Path(__file__).resolve().parents[1]
INTERNAL_KEY = "clave-interna-de-prueba"
APP_SECRET = "meta-secret"


# ── Ayudantes ────────────────────────────────────────────────────────────────

def _migrated_db(path: Path) -> Path:
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(path)
    migrate_channel_schema(conn)
    conn.close()
    return path


def _settings(tmp_path: Path, name: str) -> ChannelSettings:
    db = _migrated_db(tmp_path / f"{name}_erp.sqlite3")
    return ChannelSettings(erp_db_path=str(db),
                           context_db_path=str(tmp_path / f"{name}_conversaciones.sqlite3"))


@pytest.fixture
def channel_env(monkeypatch):
    from whatsapp_service.config import settings

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("WA_ALLOW_UNSIGNED_WEBHOOKS", raising=False)
    monkeypatch.delenv("WA_INTEGRATION_INSTANCE_ID", raising=False)
    monkeypatch.setattr(settings, "get_app_secret", lambda: APP_SECRET)
    monkeypatch.setattr(settings, "get_internal_api_key", lambda: INTERNAL_KEY)
    monkeypatch.setattr(settings, "is_production", lambda: False)
    service_auth.reset_nonce_cache()
    yield
    service_auth.reset_nonce_cache()


def _signed_meta(payload: dict) -> tuple[bytes, dict]:
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return body, {"X-Hub-Signature-256": signature, "Content-Type": "application/json"}


def _service_headers(body: bytes = b"", nonce: str = "n-1") -> dict:
    ts = str(int(time.time()))
    return {"X-Service-Id": "erp-core", "X-Timestamp": ts, "X-Nonce": nonce,
            "X-Signature": sign_request("erp-core", ts, nonce, body, INTERNAL_KEY)}


def _text_message(message_id: str) -> dict:
    return {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "pn-prueba"},
        "messages": [{"id": message_id, "from": "5215550001111", "timestamp": "1700000000",
                      "type": "text", "text": {"body": "hola"}}],
    }}]}]}


def _logged_ids(context_db: str) -> set:
    conn = sqlite3.connect(context_db)
    try:
        return {r[0] for r in conn.execute("SELECT message_id FROM message_log")}
    finally:
        conn.close()


# ── Criterio 1: main.py sólo crea la app ─────────────────────────────────────

ALLOWED_MAIN_IMPORTS = {
    "__future__", "logging", "whatsapp_service.config.settings",
    "backend.security.audit.sensitive_data_redaction",
    "whatsapp_service.bootstrap.application_factory",
}


def main_violations(source: str) -> list:
    tree = ast.parse(source)
    problems = []
    app_assigned = False
    for node in tree.body:
        if isinstance(node, ast.Import):
            problems += [f"import {a.name}" for a in node.names if a.name not in ALLOWED_MAIN_IMPORTS]
        elif isinstance(node, ast.ImportFrom):
            if node.module not in ALLOWED_MAIN_IMPORTS:
                problems.append(f"from {node.module}")
        elif isinstance(node, ast.Expr):
            ok = isinstance(node.value, ast.Constant) or (
                isinstance(node.value, ast.Call)
                and ast.unparse(node.value.func) in ("logging.basicConfig", "install_redaction_filter"))
            if not ok:
                problems.append(f"línea {node.lineno}: {ast.unparse(node)}")
        elif isinstance(node, ast.Assign):
            if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "app" and isinstance(node.value, ast.Call)
                    and ast.unparse(node.value) == "create_app()"):
                app_assigned = True
            else:
                problems.append(f"línea {node.lineno}: {ast.unparse(node)}")
        else:
            problems.append(f"línea {node.lineno}: {type(node).__name__}")
    if not app_assigned:
        problems.append("no define app = create_app()")
    return problems


def test_main_only_configures_logging_and_creates_the_app():
    source = (SERVICE / "main.py").read_text(encoding="utf-8")
    assert len(source.splitlines()) <= 40
    assert main_violations(source) == []


def test_main_guard_detects_service_construction():
    seeded = (SERVICE / "main.py").read_text(encoding="utf-8") + (
        "\nfrom whatsapp_service.erp.bridge import ERPBridge\nerp = ERPBridge('x')\n")
    assert len(main_violations(seeded)) == 2


# ── Criterio 2: mismas rutas desde la fábrica ────────────────────────────────

def test_factory_app_has_exactly_the_routes_fixed_before_the_change():
    assert _route_set(create_app()) == EXPECTED_ROUTES


# ── Criterio 3: sin estado mutable de módulo para inyectar dependencias ──────

# D4 a): `config/settings.py` es configuración de proceso de sólo lectura (lee
# el entorno y crea el SecretStore al importarse); no inyecta dependencias.
MODULE_STATE_EXCEPTIONS = {"service_host.py", "config/settings.py"}


def module_state_violations(source: str, name: str = "<src>") -> list:
    tree = ast.parse(source)
    problems = [f"{name}:{n.lineno}: global {', '.join(n.names)}"
                for n in ast.walk(tree) if isinstance(n, ast.Global)]
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if targets and isinstance(value, ast.Constant) and value.value is None:
            problems.append(f"{name}:{node.lineno}: marcador de inyección "
                            f"{ast.unparse(targets[0])} = None")
    return problems


def _channel_sources():
    for path in sorted(SERVICE.rglob("*.py")):
        rel = path.relative_to(SERVICE).as_posix()
        if rel.startswith("tests/") or rel in MODULE_STATE_EXCEPTIONS:
            continue
        yield rel, path.read_text(encoding="utf-8-sig")


def test_no_module_globals_inject_dependencies():
    problems = []
    for rel, source in _channel_sources():
        problems += module_state_violations(source, rel)
    assert problems == []


def test_module_state_guard_fails_with_a_seeded_file():
    seeded = ("_router = None\n\n"
              "def init_router(router):\n"
              "    global _router\n"
              "    _router = router\n")
    assert len(module_state_violations(seeded)) == 2



# Ajuste 2026-12-02: el limitador por teléfono es estado mutable compartido;
# vive en el runtime de cada app, no como instancia de módulo.
def module_limiter_violations(source: str, name: str = "<src>") -> list:
    problems = []
    for node in ast.parse(source).body:
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if (isinstance(value, ast.Call)
                and ast.unparse(value.func).split(".")[-1] == "RateLimiter"):
            problems.append(f"{name}:{node.lineno}: RateLimiter de módulo")
    return problems


def test_no_module_level_rate_limiter():
    problems = []
    for rel, source in _channel_sources():
        problems += module_limiter_violations(source, rel)
    assert problems == []


def test_module_limiter_guard_fails_with_a_seeded_file():
    seeded = ("from whatsapp_service.middleware.rate_limiter import RateLimiter\n"
              "_rate_limiter = RateLimiter()\n")
    assert len(module_limiter_violations(seeded)) == 1

# ── Criterio 4: sin localizador de servicios ────────────────────────────────

def locator_violations(source: str, name: str = "<src>") -> list:
    tree = ast.parse(source)
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("bootstrap.composition_root"):
            problems.append(f"{name}:{node.lineno}: importa el CompositionRoot")
        if isinstance(node, ast.FunctionDef) and node.name == "__init__":
            params = [a.arg for a in node.args.args + node.args.kwonlyargs]
            if "root" in params:
                problems.append(f"{name}:{node.lineno}: __init__ recibe root")
        if isinstance(node, ast.Attribute) and node.attr == "_root":
            problems.append(f"{name}:{node.lineno}: guarda el root")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "registry"):
            problems.append(f"{name}:{node.lineno}: registry.get")
    return problems


def test_services_receive_explicit_dependencies_not_the_root():
    problems = []
    for rel, source in _channel_sources():
        if rel.startswith(("application/", "infrastructure/")):
            problems += locator_violations(source, rel)
    assert problems == []


def test_registry_is_only_read_by_health_validator_and_root():
    readers = set()
    for rel, source in _channel_sources():
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("get", "has", "names")
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "registry"
                    and ast.unparse(node.func.value.value) in ("root", "self")):
                readers.add(rel)
    # `router/number_router.py` usa `self.registry`, que es el NumberRegistry.
    assert readers <= {"bootstrap/health_checks.py", "bootstrap/dependency_graph_validator.py",
                       "bootstrap/composition_root.py", "router/number_router.py"}


def test_locator_guard_fails_with_a_seeded_file():
    seeded = ("class Service:\n"
              "    def __init__(self, root):\n"
              "        self._root = root\n\n"
              "    def run(self):\n"
              "        return self._root.registry.get('x')\n")
    assert len(locator_violations(seeded)) >= 3


# ── Criterio 5: dos apps en un proceso no comparten nada ─────────────────────

LEGACY_MINIMUM = """
    CREATE TABLE clientes (id TEXT PRIMARY KEY, nombre TEXT, telefono TEXT, activo INTEGER);
    CREATE TABLE sucursales (id TEXT PRIMARY KEY, nombre TEXT, direccion TEXT, activa INTEGER);
    INSERT INTO sucursales VALUES ('s-1', 'Centro', '', 1);
"""


def _with_legacy_minimum(settings: ChannelSettings) -> ChannelSettings:
    conn = sqlite3.connect(settings.erp_db_path)
    conn.executescript(LEGACY_MINIMUM)
    conn.close()
    return settings


def test_two_apps_in_one_process_keep_each_message_in_their_own_database(
        channel_env, tmp_path, monkeypatch):
    sent = []

    async def _no_network(url, payload, headers, **_kwargs):
        sent.append(payload)
        return {"ok": True, "status_code": 200, "provider_message_id": "x", "error": None, "raw": {}}

    monkeypatch.setattr("whatsapp_service.messaging.sender._post_message", _no_network)
    first = _with_legacy_minimum(_settings(tmp_path, "a"))
    second = _with_legacy_minimum(_settings(tmp_path, "b"))
    app_a = WhatsAppApplicationFactory(first).create()
    app_b = WhatsAppApplicationFactory(second).create()

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        assert app_a.state.runtime is not app_b.state.runtime
        assert app_a.state.runtime.erp.db is not app_b.state.runtime.erp.db
        body_a, headers_a = _signed_meta(_text_message("wamid-app-a"))
        body_b, headers_b = _signed_meta(_text_message("wamid-app-b"))
        assert client_a.post("/webhook", content=body_a, headers=headers_a).status_code == 200
        assert client_b.post("/webhook", content=body_b, headers=headers_b).status_code == 200

    assert _logged_ids(first.context_db_path) == {"wamid-app-a"}
    assert _logged_ids(second.context_db_path) == {"wamid-app-b"}



def test_two_apps_in_one_process_do_not_share_the_per_phone_rate_limit(
        channel_env, tmp_path, monkeypatch):
    """Ajuste 2026-12-02: agotar el límite de un teléfono en la app A no
    limita al mismo teléfono en la app B."""
    from whatsapp_service.middleware.rate_limiter import RateLimiter

    async def _no_network(url, payload, headers, **_kwargs):
        return {"ok": True, "status_code": 200, "provider_message_id": "x", "error": None, "raw": {}}

    monkeypatch.setattr("whatsapp_service.messaging.sender._post_message", _no_network)
    first = _with_legacy_minimum(_settings(tmp_path, "a"))
    second = _with_legacy_minimum(_settings(tmp_path, "b"))
    app_a = WhatsAppApplicationFactory(first).create()
    app_b = WhatsAppApplicationFactory(second).create()
    limit = RateLimiter().max_per_minute

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        for i in range(limit + 1):
            body, headers = _signed_meta(_text_message(f"wamid-a-{i}"))
            assert client_a.post("/webhook", content=body, headers=headers).status_code == 200
        body_b, headers_b = _signed_meta(_text_message("wamid-b"))
        assert client_b.post("/webhook", content=body_b, headers=headers_b).status_code == 200

    assert _logged_ids(first.context_db_path) == {f"wamid-a-{i}" for i in range(limit)}
    assert _logged_ids(second.context_db_path) == {"wamid-b"}

def test_each_request_sends_through_its_own_app_number_registry():
    """D2 b): el registro de números viaja por ContextVar fijado por la
    dependencia de la solicitud, sin global de módulo."""
    from whatsapp_service.messaging import sender
    from whatsapp_service.webhook.dependencies import bind_sender

    def _app(registry):
        app = FastAPI()

        @app.get("/quien")
        async def quien(_bound=Depends(bind_sender)):
            return {"mio": sender._number_registry.get() is registry}

        app.state.runtime = fake_runtime(sender=sender.SenderScope(registry))
        return app

    registry_a, registry_b = object(), object()
    assert TestClient(_app(registry_a)).get("/quien").json() == {"mio": True}
    assert TestClient(_app(registry_b)).get("/quien").json() == {"mio": True}
    assert sender._number_registry.get() is None


def test_workers_send_through_their_runtime_number_registry():
    from whatsapp_service.bootstrap.channel_workers import ChannelWorkers
    from whatsapp_service.messaging import sender

    registry = object()
    seen = []

    class _Dispatcher:
        async def run_once(self, limit):
            seen.append(sender._number_registry.get())
            return 0

    workers = ChannelWorkers(dispatcher=_Dispatcher(), sender=sender.SenderScope(registry))
    asyncio.run(workers.run_cycle())
    assert seen == [registry]
    assert sender._number_registry.get() is None


# ── Criterio 8: apagado ordenado y limpieza ante fallo ───────────────────────

@pytest.fixture
def opened(monkeypatch):
    """Registra el orden en que se cierran bridge, almacén y workers."""
    from whatsapp_service.bootstrap import channel_workers
    from whatsapp_service.erp import bridge as bridge_module
    from whatsapp_service.state import conversation

    events = []
    created = {"bridges": [], "stores": []}
    real_bridge, real_store = bridge_module.ERPBridge, conversation.ConversationStore

    class _Bridge(real_bridge):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["bridges"].append(self)

        def close(self):
            events.append("bridge.close")
            super().close()

    class _Store(real_store):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["stores"].append(self)

    real_stop = channel_workers.ChannelWorkers.stop

    async def _stop(self):
        events.append("workers.stop")
        await real_stop(self)

    monkeypatch.setattr(bridge_module, "ERPBridge", _Bridge)
    monkeypatch.setattr(conversation, "ConversationStore", _Store)
    monkeypatch.setattr(channel_workers.ChannelWorkers, "stop", _stop)
    created["events"] = events
    return created


def test_shutdown_stops_workers_before_closing_the_connection(channel_env, opened, tmp_path, caplog):
    app = WhatsAppApplicationFactory(_settings(tmp_path, "apagado")).create()
    with caplog.at_level(logging.DEBUG):
        with TestClient(app):
            assert app.state.runtime.workers.running
        assert not app.state.runtime.workers.running
    assert opened["events"] == ["workers.stop", "bridge.close"]
    assert "ProgrammingError" not in caplog.text
    with pytest.raises(sqlite3.ProgrammingError):
        opened["stores"][0].db.execute("SELECT 1")


@pytest.mark.parametrize("target", [
    "whatsapp_service.bootstrap.dependency_graph_validator.validate_composition_root",
    "whatsapp_service.router.message_router.MessageRouter",
])
def test_failure_midway_through_startup_closes_what_was_opened(
        channel_env, opened, tmp_path, monkeypatch, target):
    def _boom(*_args, **_kwargs):
        raise RuntimeError("fallo inyectado")

    monkeypatch.setattr(target, _boom)
    app = WhatsAppApplicationFactory(_settings(tmp_path, "fallo")).create()
    with pytest.raises(RuntimeError, match="fallo inyectado"):
        with TestClient(app):
            pass
    assert [b._conn for b in opened["bridges"]] == [None]
    for store in opened["stores"]:
        with pytest.raises(sqlite3.ProgrammingError):
            store.db.execute("SELECT 1")
    assert getattr(app.state, "runtime", None) is None
    assert "workers.stop" not in opened["events"]


# ── Criterio 9: delivery_router usa la conexión del runtime ──────────────────

def test_delivery_router_reads_from_the_runtime_connection(channel_env, tmp_path, monkeypatch):
    settings = _settings(tmp_path, "delivery")
    conn = sqlite3.connect(settings.erp_db_path)
    conn.executescript("""
        CREATE TABLE clientes (id TEXT PRIMARY KEY, nombre TEXT, telefono TEXT);
        CREATE TABLE ventas (id TEXT PRIMARY KEY, folio TEXT, cliente_id TEXT, total TEXT,
                             estado TEXT, sucursal_id TEXT, fecha TEXT, canal TEXT);
        CREATE TABLE detalles_venta (id TEXT PRIMARY KEY, venta_id TEXT, producto_id TEXT,
                                     cantidad TEXT, precio_unitario TEXT, subtotal TEXT);
        CREATE TABLE products (id TEXT PRIMARY KEY, name TEXT, base_unit_id TEXT);
        CREATE TABLE units_of_measure (id TEXT PRIMARY KEY, code TEXT);
        INSERT INTO clientes VALUES ('c-1', 'Cliente Uno', '+525512345678');
        INSERT INTO ventas VALUES ('v-1', 'WA-1', 'c-1', '150.00', 'pendiente_wa', 's-1',
                                   '2026-12-01 10:00:00', 'whatsapp');
    """)
    conn.commit()
    conn.close()

    # El nonce persistente de la autenticación de servicio (SDLC-WA-009) abre
    # su propia conexión; no es de este router y se deja fuera del espía.
    monkeypatch.setattr(service_auth, "_persistent_nonce_seen", lambda *_args: False)
    app = WhatsAppApplicationFactory(settings).create()
    with TestClient(app) as client:
        opened_connections = []
        real_connect = sqlite3.connect

        def _spy(*args, **kwargs):
            opened_connections.append(args)
            return real_connect(*args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", _spy)
        response = client.get("/api/delivery/orders/pending", headers=_service_headers())
        monkeypatch.setattr(sqlite3, "connect", real_connect)

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert [o["venta_id"] for o in body["orders"]] == ["v-1"]
    assert body["orders"][0]["cliente_nombre"] == "Cliente Uno"
    assert opened_connections == []


# ── Criterio 10: sin runtime, 503 y no un 500 ────────────────────────────────

@pytest.mark.parametrize("method, path, signed", [
    ("post", "/webhook", "meta"),
    ("post", "/webhook/mercadopago?data.id=1", None),
    ("get", "/api/delivery/orders/pending", "service"),
    ("post", "/api/delivery/orders/status", "service"),
    ("get", "/diagnostics", "service"),
    ("post", "/api/notify/send", "service"),
    ("post", "/api/notify/v2/send", "service"),
])
def test_channel_route_without_runtime_answers_503(channel_env, method, path, signed):
    client = TestClient(create_app(), raise_server_exceptions=False)  # sin lifespan
    payload = {"phone": "+525512345678", "message": "hola", "whatsapp_order_id": "venta:v-1",
               "status": "entregado", "action": "payment.created", "data": {"id": "1"},
               "entry": []}
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if signed == "meta":
        body, headers = _signed_meta({"entry": []})
    elif signed == "service":
        headers.update(_service_headers(body if method == "post" else b""))
    kwargs = {"headers": headers}
    if method == "post":
        kwargs["content"] = body
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 503
    assert response.json() == {"status": "UNKNOWN"}
