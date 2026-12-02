# erp/bridge.py — Puente al ERP existente
"""
Wrapper que conecta con los use cases y servicios del ERP
sin modificar ningún archivo existente.

IMPORTANTE: Todo acceso al ERP pasa por aquí.
No se importa nada del ERP directamente en los flows.

Modo de operación:
  - Si api_url + api_key están configurados, las operaciones de escritura
    (crear_pedido_wa, create_cliente_minimo, actualizar_estado_pedido) usan
    el REST API Gateway.
  - Las consultas sin endpoint REST todavía usan conexión directa a SQLite
    (fallback modo desarrollo — ver WHATSAPP_AUDIT.md §Fallback SQLite).
  - Configura ERP_API_URL y ERP_API_KEY en el entorno del microservicio WA.

GATEWAY INTERFACES:
  CustomerGateway  — clientes (find, create)
  OrderGateway     — ventas/pedidos (crear, estado, último)
  QuoteGateway     — cotizaciones
  PaymentGateway   — anticipos y pagos
  InventoryGateway — stock y órdenes de compra
  DeliveryGateway  — programación de entregas
"""
from __future__ import annotations
from decimal import Decimal
from whatsapp_service.domain.money import HUNDRED, JSON_HEADERS, ZERO, dumps_decimal, quantize_money, to_decimal
import os
import sqlite3
import logging
from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any
from whatsapp_service.config.settings import is_production
from whatsapp_service.phone_number import possible_match_key
from backend.shared.phone import same_phone
from whatsapp_service.erp.catalog_sql import (
    CATALOG_SELECT, OFFERABLE, catalog_params, catalog_row, product_category_name,
)
from whatsapp_service.erp.gateways.api_client import ERPApiClient
from whatsapp_service.erp.gateways.sqlite_connection import ERPSqliteConnection
from whatsapp_service.erp.gateways.customer_gateway import CustomerGateway as CustomerWriteGateway
from whatsapp_service.erp.gateways.order_gateway import OrderGateway as OrderWriteGateway
from whatsapp_service.erp.gateways.quote_gateway import QuoteGateway as QuoteWriteGateway
from whatsapp_service.erp.gateways.payment_gateway import PaymentGateway as PaymentWriteGateway
from whatsapp_service.erp.gateways.inventory_gateway import InventoryGateway as InventoryWriteGateway
from whatsapp_service.erp.gateways.delivery_gateway import DeliveryGateway as DeliveryWriteGateway

logger = logging.getLogger("wa.erp")

#: Identidad de servicio con que el canal firma sus llamadas al ERP (SDLC-WA-009).
WHATSAPP_CHANNEL_SERVICE = "whatsapp-channel"


def _new_customer_id() -> str:
    """UUIDv7 for a `clientes.id` row created from this dev-only fallback
    (CRM-25), from the ERP's canonical generator (`backend.shared.ids.new_uuid`,
    REGLA CERO — the only entity-id generator every writer of this shared table
    must use)."""
    # SDLC-WA-007: sin respaldo `uuid4` ni manipulación de `sys.path`; el
    # paquete del ERP ya es dependencia del canal (este módulo importa
    # `backend.shared.phone`).
    from backend.shared.ids import new_uuid
    return new_uuid()


class AmbiguousCustomerPhoneError(LookupError):
    """SDLC-WA-012: más de un cliente activo tiene exactamente este teléfono.
    La identidad queda sin resolver: no se le carga nada a ninguno."""

    def __init__(self, phone: str, customer_ids) -> None:
        self.phone = phone
        self.customer_ids = [str(c) for c in customer_ids]
        super().__init__(
            f"{len(self.customer_ids)} clientes activos comparten el teléfono; "
            "identidad sin resolver")


# Dígitos de `clientes.telefono` sin separadores comunes, para acotar en SQL.
_SQL_PHONE_DIGITS = (
    "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(COALESCE(telefono,''),"
    " '+',''), ' ',''), '-',''), '(',''), ')',''), '.','')"
)


def _single_exact_phone_match(phone: str, candidates) -> Optional[Dict]:
    exact = [c for c in candidates if same_phone(phone, c.get("telefono"))]
    if not exact:
        return None
    if len(exact) > 1:
        raise AmbiguousCustomerPhoneError(phone, [c.get("id") for c in exact])
    return exact[0]


# ── Gateway interfaces ────────────────────────────────────────────────────────

class CustomerGateway(ABC):
    @abstractmethod
    def find_by_phone(self, phone: str) -> Optional[Dict]: ...
    @abstractmethod
    def create_minimal(self, nombre: str, telefono: str) -> int: ...
    @abstractmethod
    def get_credit(self, cliente_id: str) -> Decimal: ...


class OrderGateway(ABC):
    @abstractmethod
    def create(self, items: List[Dict], cliente_id: str, sucursal_id: str,
               tipo_entrega: str, **kwargs) -> Dict: ...
    @abstractmethod
    def update_status(self, pedido_id: str, estado: str, notas: str = "") -> bool: ...
    @abstractmethod
    def get_last(self, cliente_id: str) -> Optional[Dict]: ...
    @abstractmethod
    def get_by_folio(self, folio: str) -> Optional[Dict]: ...


class QuoteGateway(ABC):
    @abstractmethod
    def create_quote(self, items: List[Dict], cliente_id: str,
               sucursal_id: str, usuario: str = "whatsapp") -> Dict: ...
    @abstractmethod
    def convert_to_order(self, cotizacion_id: str,
                         usuario: str = "whatsapp") -> Optional[Dict]: ...


class PaymentGateway(ABC):
    @abstractmethod
    def needs_advance(self, cliente_id: str, total: Decimal,
                      programado: bool = False) -> bool: ...
    @abstractmethod
    def register_advance(self, venta_id: str, monto: Decimal,
                         metodo: str = "mercadopago") -> int: ...
    @abstractmethod
    def confirm_payment(self, venta_id: str, monto: Decimal,
                        referencia: str = "", metodo: str = "mercadopago") -> bool: ...
    @abstractmethod
    def get_advance_rules(self, cliente_id: str, total: Decimal,
                          items: Optional[List[Dict]] = None) -> Dict: ...


class InventoryGateway(ABC):
    @abstractmethod
    def check_stock(self, items: List[Dict], sucursal_id: str) -> List[Dict]: ...
    @abstractmethod
    def create_purchase_order(self, producto_id: str, cantidad: Decimal,
                              sucursal_id: str, notas: str = "") -> Optional[int]: ...


class DeliveryGateway(ABC):
    @abstractmethod
    def schedule(self, venta_id: str, direccion: str,
                 fecha_entrega: str = "", telefono_cliente: str = "") -> bool: ...


class ERPBridge(CustomerGateway, OrderGateway, QuoteGateway,
                PaymentGateway, InventoryGateway, DeliveryGateway):
    """
    Puente al ERP — implementa todos los gateways.
    Writes van por REST API cuando ERP_API_URL está configurado;
    fallback a SQLite directo solo en modo desarrollo (marcado con TODO abajo).
    """

    def __init__(self, db_path: str,
                 api_url: str = "",
                 api_key: str = ""):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

        # REST API settings (override with env vars)
        self._api_url = (api_url or os.environ.get("ERP_API_URL", "")).rstrip("/")
        self._explicit_api_key = api_key
        self._http: Any = None  # httpx.Client, lazy
        self.api_client = ERPApiClient(self)
        self.sqlite = ERPSqliteConnection(self)
        self.customer_gateway = CustomerWriteGateway(self)
        self.order_gateway = OrderWriteGateway(self)
        self.quote_gateway = QuoteWriteGateway(self)
        self.payment_gateway = PaymentWriteGateway(self)
        self.inventory_gateway = InventoryWriteGateway(self)
        self.delivery_gateway = DeliveryWriteGateway(self)

    # ── HTTP client ───────────────────────────────────────────────────────────

    def _bridge_customer_to_crm(self, legacy_customer_id: str) -> None:
        """Eagerly create/resolve this customer's Customer Master bridge
        row (CRM-25), same eager-bridge pattern as `ModuloVentas`/
        `api/routers/clientes.py`. Dev-only (this method is only reached
        from the SQLite fallback path, itself blocked in production) —
        never blocks customer creation."""
        try:
            # SDLC-WA-016: sin tocar `sys.path` en ejecución; el paquete del ERP
            # ya es dependencia importable del canal.
            from backend.application.customers.use_cases.legacy_customer_bridge_use_cases import (
                ResolveLegacyCustomerUseCase,
            )
            ResolveLegacyCustomerUseCase().execute(
                self.db, legacy_customer_id=str(legacy_customer_id))
        except Exception as exc:
            logger.debug("CRM legacy customer bridge (eager, WA fallback): %s", exc)

    @property
    def _api_key(self) -> str:
        """SDLC-WA-008: la llave se resuelve por el almacén de secretos (con
        `ERP_API_KEY` sólo como respaldo) y sólo cuando hay URL de la API."""
        if self._explicit_api_key:
            return self._explicit_api_key
        if not self._api_url:
            return ""
        from whatsapp_service.config.settings import get_erp_api_key
        return get_erp_api_key()

    @property
    def _use_api(self) -> bool:
        return bool(self._api_url and self._api_key)

    @property
    def _client(self):
        """Lazy httpx.Client. SDLC-WA-009: cada solicitud se firma (HMAC con
        identidad de servicio, `kid`, timestamp, nonce y correlation_id); ya no
        viaja una `X-API-Key` fija."""
        if self._http is None:
            import httpx
            extra = {"transport": self._transport} if getattr(self, "_transport", None) else {}
            self._http = httpx.Client(
                base_url=self._api_url,
                timeout=10,
                event_hooks={"request": [self._sign_request]},
                **extra,
            )
        return self._http

    def _sign_request(self, request) -> None:
        from backend.shared.security.service_signature import signed_headers
        from whatsapp_service.config import settings
        request.headers.update(signed_headers(
            method=request.method, path=request.url.raw_path.decode("ascii"),
            body=request.content, service_id=WHATSAPP_CHANNEL_SERVICE,
            key_id=settings.get_erp_api_key_id(), secret=self._api_key))

    def _api_get(self, path: str, **params) -> Any:
        resp = self._client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    def _api_post(self, path: str, body: dict) -> Any:
        resp = self._client.post(path, content=dumps_decimal(body), headers=JSON_HEADERS)
        resp.raise_for_status()
        return resp.json()

    def _api_patch(self, path: str, **params) -> Any:
        resp = self._client.patch(path, params=params)
        resp.raise_for_status()
        return resp.json()

    def _assert_sqlite_write_allowed(self, operation_name: str) -> None:
        if is_production() and not self._use_api:
            raise RuntimeError(
                f"[{operation_name}] SQLite write blocked in production. "
                "Configure ERP_API_URL + ERP_API_KEY."
            )

    def _handle_api_write_failure(self, operation_name: str, exc: Exception) -> None:
        if is_production():
            raise RuntimeError(
                f"[{operation_name}] ERP API write failed in production; "
                "SQLite fallback is disabled."
            ) from exc
        logger.warning("%s via API failed: %s — fallback to DB", operation_name, exc)

    # ── Direct SQLite connection (read-only fallback) ─────────────────────────

    @property
    def db(self) -> sqlite3.Connection:
        if not self._conn:
            from pathlib import Path
            path = Path(self.db_path).resolve()
            if not path.is_file():
                raise RuntimeError("ERP database does not exist; check ERP_DB_PATH and initialize it with the ERP")
            self._conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    # ── Sucursales ────────────────────────────────────────────────────────────

    def get_sucursales(self) -> List[Dict]:
        rows = self.db.execute(
            "SELECT id, nombre, COALESCE(direccion,'') as direccion "
            "FROM sucursales WHERE activa=1 ORDER BY nombre"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_sucursal(self, sucursal_id: str) -> Optional[Dict]:
        row = self.db.execute(
            "SELECT id, nombre FROM sucursales WHERE id=? AND activa=1",
            (sucursal_id,)
        ).fetchone()
        return dict(row) if row else None

    # ── Clientes ──────────────────────────────────────────────────────────────

    # CustomerGateway impl
    def find_by_phone(self, phone: str) -> Optional[Dict]:
        return self.find_cliente_by_phone(phone)

    def create_minimal(self, nombre: str, telefono: str) -> int:
        return self.create_cliente_minimo(nombre, telefono)

    def get_credit(self, cliente_id: str) -> Decimal:
        return self.get_credito_disponible(cliente_id)

    def find_cliente_by_phone(self, phone: str) -> Optional[Dict]:
        return self.customer_gateway.find_by_phone(phone)

    def _find_cliente_by_phone_impl(self, phone: str) -> Optional[Dict]:
        """SDLC-WA-012: los últimos 10 dígitos sólo acotan candidatos; el cliente
        es el que tiene EXACTAMENTE el mismo E.164. Un empate no se adivina."""
        phone_clean = possible_match_key(phone)
        if not phone_clean:
            return None

        if self._use_api:
            try:
                data = self._api_get("/api/v1/clientes", q=phone_clean, limit=50)
                clientes = data.get("clientes", [])
                cliente = _single_exact_phone_match(phone, clientes)
                if cliente is None:
                    return self._find_linked_customer(phone)
                cliente["credito_disponible"] = (
                    cliente.get("credit_limit", 0) - cliente.get("credit_balance", 0)
                )
                return cliente
            except AmbiguousCustomerPhoneError:
                raise
            except Exception as exc:
                logger.warning("find_cliente_by_phone via API failed: %s — fallback to DB", exc)

        rows = self.db.execute(f"""
            SELECT *
            FROM clientes
            WHERE {_SQL_PHONE_DIGITS} LIKE ? AND activo=1
        """, (f"%{phone_clean}",)).fetchall()

        cliente = _single_exact_phone_match(phone, [dict(r) for r in rows])
        if cliente is None:
            return self._find_linked_customer(phone)
        cliente["credito_disponible"] = (
            cliente.get("credit_limit", 0) - cliente.get("credit_balance", 0)
        )
        return cliente

    def _find_linked_customer(self, phone: str) -> Optional[Dict]:
        """SDLC-WA-034: el cliente registrado por WhatsApp vive en el maestro
        `customers`, vinculado a su número en `whatsapp_identities` (sólo lectura)."""
        digitos = "".join(c for c in str(phone or "") if c.isdigit())
        if not digitos:
            return None
        try:
            fila = self.db.execute(
                "SELECT c.id, c.display_name FROM whatsapp_identities w"
                " JOIN customers c ON c.id = w.customer_id"
                " WHERE w.wa_id=? AND w.identity_status <> 'BLOCKED'", (digitos,)).fetchone()
        except sqlite3.Error as exc:
            logger.debug("Vínculo de identidad no disponible: %s", exc)
            return None
        if fila is None:
            return None
        return {"id": fila[0], "nombre": fila[1], "telefono": phone,
                "credit_limit": 0, "credit_balance": 0, "credito_disponible": 0}

    def create_cliente_minimo(self, nombre: str, telefono: str) -> int:
        return self.customer_gateway.create_minimal(nombre, telefono)

    def _create_cliente_minimo_impl(self, nombre: str, telefono: str) -> int:
        """Crea un cliente con datos mínimos (registro rápido por WA)."""
        if self._use_api:
            try:
                data = self._api_post("/api/v1/clientes", {
                    "nombre": nombre,
                    "telefono": telefono,
                })
                return data["cliente_id"]
            except Exception as exc:
                self._handle_api_write_failure("create_cliente_minimo", exc)

        self._assert_sqlite_write_allowed("create_cliente_minimo")
        # CRM-25: `clientes.id` is TEXT PRIMARY KEY (UUIDv7, REGLA CERO) —
        # this INSERT previously omitted `id` entirely and returned
        # `cursor.lastrowid` (the hidden internal ROWID, not the real PK,
        # since TEXT PRIMARY KEY doesn't alias rowid the way INTEGER
        # PRIMARY KEY does), silently inserting a row with a NULL id. Only
        # reachable in dev (production always uses the REST path above,
        # blocked from this fallback by `_assert_sqlite_write_allowed`).
        cliente_id = _new_customer_id()
        self.db.execute(
            "INSERT INTO clientes (id, nombre, telefono, activo) VALUES (?, ?, ?, 1)",
            (cliente_id, nombre, telefono))
        self.db.commit()
        self._bridge_customer_to_crm(cliente_id)
        return cliente_id

    # ── Registro con aviso de privacidad (SDLC-WA-034) ───────────────────────

    def get_aviso_privacidad(self) -> Optional[Dict]:
        """Aviso simplificado vigente (versión, vigencia y texto con la razón
        social y el enlace de la empresa). None si no hay contrato con el ERP o si
        la empresa no lo tiene configurado: entonces no se registra a nadie."""
        if not self._use_api:
            return None
        try:
            return self._api_get("/api/v1/clientes/aviso-privacidad")
        except Exception as exc:
            logger.warning("Aviso de privacidad no disponible: %s", exc)
            return None

    def registrar_cliente_con_aviso(self, *, nombre: str, telefono: str, direccion: str,
                                    aviso_version: str,
                                    operation_id: str = "") -> Optional[Dict]:
        """Alta en el ERP sólo con el aviso aceptado (`POST /api/v1/clientes/
        registro`): Clientes crea al cliente, Privacidad guarda la versión en su
        consentimiento `PRIVACY_NOTICE` y se vincula el número. Sin respaldo
        SQLite: el canal no inserta clientes."""
        if not self._use_api:
            return None
        from backend.shared.ids import new_uuid
        return self._api_post("/api/v1/clientes/registro", {
            "operation_id": operation_id or new_uuid(), "telefono": telefono,
            "nombre": nombre, "direccion": direccion, "aviso_version": aviso_version,
            "acepta_aviso": True})

    # ── Promociones: baja/alta/estado (SDLC-WA-035) ───────────────────────────

    def baja_promociones(self, telefono: str, origen: str = "palabra de baja",
                         operation_id: str = "") -> Dict:
        """Baja SÓLO de marketing por el caso de uso de Privacidad del ERP.
        Sin contrato con el ERP lanza: la baja nunca se confirma sin registrarse."""
        if not self._use_api:
            raise RuntimeError("[baja_promociones] Sin contrato del ERP (ERP_API_URL).")
        from backend.shared.ids import new_uuid
        return self._api_post("/api/v1/clientes/promociones/baja", {
            "operation_id": operation_id or new_uuid(), "telefono": telefono,
            "origen": origen})

    def alta_promociones(self, telefono: str, origen: str = "ALTA",
                         operation_id: str = "") -> Dict:
        if not self._use_api:
            raise RuntimeError("[alta_promociones] Sin contrato del ERP (ERP_API_URL).")
        from backend.shared.ids import new_uuid
        return self._api_post("/api/v1/clientes/promociones/alta", {
            "operation_id": operation_id or new_uuid(), "telefono": telefono,
            "origen": origen})

    def estado_promociones(self, telefono: str) -> Optional[Dict]:
        """None sin contrato con el ERP: quien envía marketing lo toma como «no»."""
        if not self._use_api:
            return None
        return self._api_get("/api/v1/clientes/promociones/estado", telefono=telefono)

    def close(self) -> None:
        """Cierra la conexión SQLite y el cliente HTTP si se abrieron."""
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None
        if self._http is not None:
            try:
                self._http.close()
            finally:
                self._http = None

    def get_crm_summary(self, cliente_id: str) -> Optional[Dict]:
        """CRM-21: loyalty tier/points + order-history summary from the
        Customer Master's read-side integration layer
        (`GET /api/v1/clientes/{id}/crm-summary`, ERP-side only). REST-only
        — unlike the other gateway methods here, no SQLite fallback: the
        CRM query services this endpoint wraps live in the ERP's own
        Python package (permission-gated Unit-of-Work queries), not
        something this microservice can reach directly against its shared
        `clientes` DB file. Returns None when the API is disabled or the
        call fails (e.g. the ERP's Customer Master permission checker isn't
        wired yet) — purely additive enrichment, never required for a
        WhatsApp reply to succeed."""
        if not self._use_api:
            return None
        try:
            return self._api_get(f"/api/v1/clientes/{cliente_id}/crm-summary")
        except Exception as exc:
            logger.debug("get_crm_summary via API failed: %s", exc)
            return None

    def get_credito_disponible(self, cliente_id: str) -> Decimal:
        row = self.db.execute("""
            SELECT COALESCE(credit_limit,0) - COALESCE(credit_balance,0)
            FROM clientes WHERE id=?
        """, (cliente_id,)).fetchone()
        return to_decimal(row[0]) if row else ZERO

    # ── Productos ─────────────────────────────────────────────────────────────

    def get_productos_by_category(self, categoria: str,
                                  sucursal_id: str) -> List[Dict]:
        # PROD-22: maestro canónico (la tabla legacy `productos` está vacía).
        rows = self.db.execute(
            CATALOG_SELECT + f" WHERE {OFFERABLE} AND LOWER(pc.name) = LOWER(:categoria)"
            " ORDER BY p.name",
            catalog_params(sucursal_id, categoria=categoria)).fetchall()
        return [catalog_row(r) for r in rows]

    def get_categorias(self, sucursal_id: str) -> List[str]:
        rows = self.db.execute(f"""
            SELECT DISTINCT pc.name
            FROM products p
            JOIN product_categories pc ON pc.id = p.category_id
            WHERE {OFFERABLE} AND COALESCE(pc.name, '') != ''
            ORDER BY pc.name
        """).fetchall()
        return [r[0] for r in rows]

    def get_producto(self, producto_id: str,
                     sucursal_id: str) -> Optional[Dict]:
        row = self.db.execute(CATALOG_SELECT + " WHERE p.id = :pid",
                              catalog_params(sucursal_id, pid=producto_id)).fetchone()
        return catalog_row(row) if row else None

    # ── Ventas / Pedidos ──────────────────────────────────────────────────────

    # OrderGateway impl
    def create(self, items: List[Dict], cliente_id: str, sucursal_id: str,
               tipo_entrega: str, **kwargs) -> Dict:
        return self.crear_pedido_wa(items, cliente_id, sucursal_id, tipo_entrega,
                                    direccion=kwargs.get("direccion",""),
                                    fecha_entrega=kwargs.get("fecha_entrega",""),
                                    notas=kwargs.get("notas",""),
                                    operation_id=kwargs.get("operation_id", ""))

    def update_status(self, pedido_id: str, estado: str, notas: str = "") -> bool:
        return self.actualizar_estado_pedido(pedido_id, estado, notas)

    def get_last(self, cliente_id: str) -> Optional[Dict]:
        return self.get_ultimo_pedido(cliente_id)

    def get_by_folio(self, folio: str) -> Optional[Dict]:
        return self.get_estado_pedido(folio)

    def crear_pedido_wa(self, items: List[Dict], cliente_id: str,
                        sucursal_id: str, tipo_entrega: str,
                        direccion: str = "", fecha_entrega: str = "",
                        notas: str = "", operation_id: str = "") -> Dict:
        return self.order_gateway.create(
            items=items, cliente_id=cliente_id, sucursal_id=sucursal_id,
            tipo_entrega=tipo_entrega, direccion=direccion,
            fecha_entrega=fecha_entrega, notas=notas, operation_id=operation_id,
        )

    def _crear_pedido_wa_impl(self, items: List[Dict], cliente_id: str,
                              sucursal_id: str, tipo_entrega: str,
                              direccion: str = "", fecha_entrega: str = "",
                              notas: str = "", operation_id: str = "") -> Dict:
        """
        Crea un pedido desde WhatsApp por el contrato del ERP (SDLC-WA-003):
        `POST /api/v1/pedidos` → `customer_orders` por `CaptureOrderUseCase`.

        Un solo camino: sin API configurada no hay respaldo SQLite (escribía
        `ventas` con `lastrowid` como identidad). El canal no manda precio: lo
        pone el ERP, y el total/id que se devuelven son los del dueño del dato.
        """
        if not self._use_api:
            raise RuntimeError(
                "[crear_pedido_wa] Sin contrato del ERP: configure ERP_API_URL y la "
                "llave de servicio del canal (SDLC-WA-003/009).")
        from backend.shared.ids import new_uuid
        api_items = [{"producto_id": it["producto_id"], "nombre": it.get("nombre", ""),
                      "cantidad": to_decimal(it["cantidad"])} for it in items]
        data = self._api_post("/api/v1/pedidos", {
            "operation_id":  operation_id or new_uuid(),
            "cliente_id":    cliente_id,
            "items":         api_items,
            "tipo_entrega":  tipo_entrega,
            "direccion":     direccion,
            "fecha_entrega": fecha_entrega,
            "notas":         notas,
            "sucursal_id":   sucursal_id,
            "canal":         "whatsapp",
        })
        pedido_id = str(data["pedido_id"])
        total = to_decimal(data["total"])
        lineas = data.get("items") or api_items
        self._notify_pos_new_order(
            venta_id=pedido_id, folio=data["folio"], total=total,
            cliente_id=cliente_id, sucursal_id=sucursal_id, tipo_entrega=tipo_entrega,
            direccion=direccion, items=lineas, fecha_entrega=fecha_entrega,
        )
        return {"venta_id": pedido_id, "folio": str(data["folio"]), "total": total,
                "items": lineas}

    def responder_ajuste_peso(self, telefono: str, acepta: bool,
                              operation_id: str = "") -> Optional[Dict]:
        """SDLC-WA-029: la respuesta del cliente a un ajuste de peso es un comando
        a Orders (`POST /api/v1/pedidos/ajuste-peso/respuesta`). None si el ERP no
        tiene ajuste pendiente para ese teléfono; nunca se escribe `delivery_*`."""
        if not self._use_api:
            raise RuntimeError(
                "[responder_ajuste_peso] Sin contrato del ERP: configure ERP_API_URL y la "
                "llave de servicio del canal (SDLC-WA-003/009).")
        from backend.shared.ids import new_uuid
        try:
            return self._api_post("/api/v1/pedidos/ajuste-peso/respuesta", {
                "operation_id": operation_id or new_uuid(), "telefono": telefono,
                "acepta": bool(acepta)})
        except Exception as exc:
            if getattr(getattr(exc, "response", None), "status_code", None) == 404:
                return None
            raise

    def _notify_pos_new_order(self, *, venta_id: str, folio: str, total: Decimal,
                              cliente_id: str, sucursal_id: str, tipo_entrega: str,
                              direccion: str = "", items: Optional[List[Dict]] = None,
                              fecha_entrega: str = "") -> None:
        """Puente persistente WA → ERP desktop: evento + inbox POS."""
        try:
            cliente = self.db.execute(
                "SELECT COALESCE(nombre, '') AS nombre FROM clientes WHERE id=?",
                (cliente_id,)
            ).fetchone()
            cliente_nombre = cliente["nombre"] if cliente and cliente["nombre"] else "Cliente WhatsApp"
        except Exception:
            cliente_nombre = "Cliente WhatsApp"
        try:
            from whatsapp_service.erp.pos_notifier import POSNotifier
            notifier = POSNotifier(self.db)
            if fecha_entrega:
                notifier.notify_scheduled_whatsapp_order(
                    venta_id=venta_id,
                    folio=folio,
                    cliente_id=cliente_id,
                    cliente_nombre=cliente_nombre,
                    total=total,
                    sucursal_id=sucursal_id,
                    tipo_entrega=tipo_entrega,
                    scheduled_at=fecha_entrega,
                    direccion=direccion,
                    items=items or [],
                )
            else:
                notifier.notify_new_whatsapp_order(
                    venta_id=venta_id,
                    folio=folio,
                    cliente_id=cliente_id,
                    cliente_nombre=cliente_nombre,
                    total=total,
                    sucursal_id=sucursal_id,
                    tipo_entrega=tipo_entrega,
                    direccion=direccion,
                    items=items or [],
                )
            # SDLC-WA-005: el aviso opcional por `core.services.desktop_notification_service`
            # se quitó: el paquete ya no existe y el aviso al POS es la bandeja de arriba.
        except Exception as exc:
            logger.warning("No se pudo notificar pedido WA al ERP: %s", exc)

    def actualizar_estado_pedido(self, pedido_id: str, estado: str,
                                  notas: str = "") -> bool:
        return self.order_gateway.update_status(pedido_id, estado, notas)

    def _actualizar_estado_pedido_impl(self, pedido_id: str, estado: str,
                                       notas: str = "") -> bool:
        """Actualiza el estado de un pedido vía API o DB directa."""
        if self._use_api:
            try:
                self._api_patch(
                    f"/api/v1/pedidos/{pedido_id}/estado",
                    estado=estado,
                    notas=notas,
                )
                return True
            except Exception as exc:
                self._handle_api_write_failure("actualizar_estado_pedido", exc)

        self._assert_sqlite_write_allowed("actualizar_estado_pedido")
        try:
            self.db.execute(
                "UPDATE ventas SET estado=? WHERE id=?",
                (estado, pedido_id)
            )
            self.db.commit()
            return True
        except Exception as exc:
            logger.warning("actualizar_estado_pedido DB fallback failed: %s", exc)
            return False

    def get_ultimo_pedido(self, cliente_id: str) -> Optional[Dict]:
        """Obtiene el último pedido del cliente para "repetir"."""
        row = self.db.execute("""
            SELECT v.id, v.folio, v.total, v.fecha
            FROM ventas v
            WHERE v.cliente_id = ? AND v.estado NOT IN ('cancelada')
            ORDER BY v.fecha DESC LIMIT 1
        """, (cliente_id,)).fetchone()
        if not row:
            return None

        items = self.db.execute("""
            SELECT producto_id, nombre, cantidad,
                   precio_unitario, COALESCE(unidad, 'kg') as unidad
            FROM detalles_venta WHERE venta_id=?
        """, (row["id"] ,)).fetchall()

        return {
            "venta_id": row["id"], "folio": row["folio"],
            "total": to_decimal(row["total"]), "fecha": row["fecha"],
            "items": [dict(i) for i in items],
        }

    def get_estado_pedido(self, folio: str) -> Optional[Dict]:
        row = self.db.execute(
            "SELECT folio, estado, total, fecha FROM ventas WHERE folio=?",
            (folio,)
        ).fetchone()
        return dict(row) if row else None

    # ── Cotizaciones ──────────────────────────────────────────────────────────

    # QuoteGateway impl (SDLC-WA-003: antes `create`, que pisaba al de pedidos)
    def create_quote(self, items: List[Dict], cliente_id: str,
                     sucursal_id: str, usuario: str = "whatsapp") -> Dict:
        return self.crear_cotizacion_wa(items, cliente_id, sucursal_id, usuario)

    def convert_to_order(self, cotizacion_id: str,
                         usuario: str = "whatsapp") -> Optional[Dict]:
        return self.convertir_cotizacion_a_venta(cotizacion_id, usuario)

    def crear_cotizacion_wa(self, items: List[Dict], cliente_id: str,
                            sucursal_id: str, usuario: str = "whatsapp") -> Dict:
        return self.quote_gateway.create(
            items=items, cliente_id=cliente_id, sucursal_id=sucursal_id, usuario=usuario
        )

    def _crear_cotizacion_wa_impl(self, items: List[Dict], cliente_id: str,
                                  sucursal_id: str, usuario: str = "whatsapp",
                                  operation_id: str = "") -> Dict:
        """Cotización por el contrato del ERP (SDLC-WA-003): `POST
        /api/v1/cotizaciones` → Quotes, que tarifica. Sin respaldo SQLite."""
        if not self._use_api:
            raise RuntimeError(
                "[crear_cotizacion_wa] Sin contrato del ERP: configure ERP_API_URL y la "
                "llave de servicio del canal (SDLC-WA-003/009).")
        from backend.shared.ids import new_uuid
        api_items = [{"producto_id": it["producto_id"], "nombre": it.get("nombre", ""),
                      "cantidad": to_decimal(it["cantidad"])} for it in items]
        data = self._api_post("/api/v1/cotizaciones", {
            "operation_id": operation_id or new_uuid(),
            "cliente_id":   cliente_id,
            "items":        api_items,
            "sucursal_id":  sucursal_id,
        })
        return {
            "cotizacion_id": str(data["cotizacion_id"]),
            "folio":         str(data["folio"]),
            "total":         to_decimal(data["total"]),
            "valid_until":   data.get("valid_until", ""),
            "items":         data.get("items") or api_items,
        }

    # ── Anticipos ─────────────────────────────────────────────────────────────

    def requiere_anticipo(self, cliente_id: str, total: Decimal,
                          programado: bool = False) -> bool:
        credito = self.get_credito_disponible(cliente_id)
        if credito < total:
            return True
        if programado:
            return True
        return False

    # PaymentGateway impl
    def needs_advance(self, cliente_id: str, total: Decimal,
                      programado: bool = False) -> bool:
        return self.requiere_anticipo(cliente_id, total, programado)

    def register_advance(self, venta_id: str, monto: Decimal,
                         metodo: str = "mercadopago") -> int:
        return self.registrar_anticipo(venta_id, monto, metodo)

    def confirm_payment(self, venta_id: str, monto: Decimal,
                        referencia: str = "", metodo: str = "mercadopago") -> bool:
        return self.confirmar_pago_anticipo(venta_id, monto, referencia, metodo)

    def get_advance_rules(self, cliente_id: str, total: Decimal,
                          items: Optional[List[Dict]] = None) -> Dict:
        return self.calcular_anticipo_rules(cliente_id, total, items)

    def registrar_anticipo(self, venta_id: str, monto: Decimal,
                           metodo: str = "mercadopago") -> int:
        return self.payment_gateway.register_advance(venta_id, monto, metodo)

    def _registrar_anticipo_impl(self, venta_id: str, monto: Decimal,
                                 metodo: str = "mercadopago") -> int:
        if self._use_api:
            try:
                data = self._api_post("/api/v1/anticipos", {
                    "venta_id": venta_id, "monto": monto, "metodo": metodo,
                })
                return data["anticipo_id"]
            except Exception as exc:
                self._handle_api_write_failure("registrar_anticipo", exc)

        self._assert_sqlite_write_allowed("registrar_anticipo")
        # Fallback SQLite — usado cuando ERP_API_URL no está configurado.
        # Endpoint REST disponible: POST /api/v1/anticipos
        cursor = self.db.execute("""
            INSERT INTO anticipos (venta_id, monto, metodo, estado, fecha)
            VALUES (?, ?, ?, 'pendiente', datetime('now'))
        """, (venta_id, monto, metodo))
        self.db.commit()
        return cursor.lastrowid

    # ── Staff / RRHH ──────────────────────────────────────────────────────────

    def get_staff_phones(self, sucursal_id: str,
                         rol: str = "") -> List[str]:
        q = ("SELECT telefono FROM empleados "
             "WHERE sucursal_id=? AND activo=1 AND telefono IS NOT NULL")
        params: list = [sucursal_id]
        if rol:
            q += " AND rol=?"
            params.append(rol)
        rows = self.db.execute(q, params).fetchall()
        return [r[0] for r in rows if r[0]]

    def close(self):
        if self._http:
            self._http.close()
            self._http = None
        if self._conn:
            self._conn.close()
            self._conn = None

    # ── Conversión Cotización → Venta ─────────────────────────────────────────

    def convertir_cotizacion_a_venta(self, cotizacion_id: str,
                                     usuario: str = "whatsapp") -> Optional[Dict]:
        return self.quote_gateway.convert_to_order(cotizacion_id, usuario)

    def _convertir_cotizacion_a_venta_impl(self, cotizacion_id: str,
                                           usuario: str = "whatsapp") -> Optional[Dict]:
        if self._use_api:
            try:
                data = self._api_patch(
                    f"/api/v1/cotizaciones/{cotizacion_id}/convertir",
                    usuario=usuario,
                )
                return {
                    "venta_id":      data["venta_id"],
                    "folio":         data.get("folio", ""),
                    "total":         data.get("total", 0),
                    "cotizacion_id": cotizacion_id,
                }
            except Exception as exc:
                self._handle_api_write_failure("convertir_cotizacion_a_venta", exc)

        self._assert_sqlite_write_allowed("convertir_cotizacion_a_venta")
        # Fallback SQLite — usado cuando ERP_API_URL no está configurado.
        # Endpoint REST disponible: PATCH /api/v1/cotizaciones/{id}/convertir
        cot = self.db.execute(
            "SELECT * FROM cotizaciones WHERE id=? AND estado='pendiente'",
            (cotizacion_id,)
        ).fetchone()
        if not cot:
            return None

        cot = dict(cot)
        items = self.db.execute(
            "SELECT * FROM cotizaciones_detalle WHERE cotizacion_id=?",
            (cotizacion_id,)
        ).fetchall()
        items = [dict(i) for i in items]

        if not items:
            return None

        result = self.crear_pedido_wa(
            items=[{
                "producto_id":    it["producto_id"],
                "nombre":         it["nombre"],
                "cantidad":       it["cantidad"],
                "precio_unitario": it["precio_unitario"],
            } for it in items],
            cliente_id=cot["cliente_id"],
            sucursal_id=cot.get("sucursal_id"),
            tipo_entrega="sucursal",
        )

        self.db.execute(
            "UPDATE cotizaciones SET estado='convertida', venta_ref_id=? WHERE id=?",
            (result["venta_id"], cotizacion_id)
        )
        self.db.commit()
        return {**result, "cotizacion_id": cotizacion_id}

    # ── Calcular anticipo según reglas del ERP ────────────────────────────────

    def calcular_anticipo_rules(self, cliente_id: str, total: Decimal,
                                 items: Optional[List[Dict]] = None) -> Dict:
        credito = self.get_credito_disponible(cliente_id)

        if credito >= total:
            if items:
                for it in items:
                    prod_id = it.get("producto_id")
                    if prod_id:
                        regla = self.db.execute("""
                            SELECT porcentaje FROM anticipo_reglas
                            WHERE tipo='categoria' AND activo=1 AND categoria = ?
                            ORDER BY porcentaje DESC LIMIT 1
                        """, (product_category_name(self.db, prod_id),)).fetchone()
                        if regla:
                            pct = to_decimal(regla[0]) / HUNDRED
                            return {"requiere": True,
                                    "monto": quantize_money(total * pct),
                                    "razon": "producto_especial"}
            return {"requiere": False, "monto": ZERO, "razon": "credito_suficiente"}

        regla_monto = self.db.execute("""
            SELECT porcentaje FROM anticipo_reglas
            WHERE tipo='monto' AND activo=1
              AND ? BETWEEN COALESCE(monto_minimo,0) AND COALESCE(monto_maximo,999999)
            ORDER BY porcentaje DESC LIMIT 1
        """, (total,)).fetchone()

        pct = to_decimal(regla_monto[0]) / HUNDRED if regla_monto else Decimal("0.5")

        return {"requiere": True,
                "monto": quantize_money(total * pct),
                "razon": "sin_credito"}

    # ── Confirmar pago de anticipo ────────────────────────────────────────────

    def confirmar_pago_anticipo(self, venta_id: str, monto: Decimal,
                                 referencia: str = "",
                                 metodo: str = "mercadopago") -> bool:
        return self.payment_gateway.confirm_payment(venta_id, monto, referencia, metodo)

    def _confirmar_pago_anticipo_impl(self, venta_id: str, monto: Decimal,
                                      referencia: str = "",
                                      metodo: str = "mercadopago") -> bool:
        if self._use_api:
            try:
                # Obtener anticipo_id del venta_id
                row = self.db.execute(
                    "SELECT id FROM anticipos WHERE venta_id=? AND estado='pendiente' LIMIT 1",
                    (venta_id,)
                ).fetchone()
                if row:
                    self._api_post(f"/api/v1/anticipos/{row[0]}/confirmar", {
                        "monto": monto, "referencia": referencia, "metodo": metodo,
                    })
                    return True
            except Exception as exc:
                self._handle_api_write_failure("confirmar_pago_anticipo", exc)

        self._assert_sqlite_write_allowed("confirmar_pago_anticipo")
        try:
            self.db.execute("""
                UPDATE anticipos SET estado='pagado', fecha_pago=datetime('now'),
                    referencia=? WHERE venta_id=? AND estado='pendiente'
            """, (referencia, venta_id))
            self.db.execute(
                "UPDATE ventas SET estado='confirmada', anticipo_pagado=? WHERE id=?",
                (monto, venta_id)
            )
            self.db.commit()
            return True
        except Exception as e:
            logger.warning("confirmar_pago_anticipo: %s", e)
            return False

    # ── Verificar stock y generar OC ──────────────────────────────────────────

    def verificar_stock_items(self, items: List[Dict],
                               sucursal_id: str) -> List[Dict]:
        return self.inventory_gateway.check_stock(items, sucursal_id)

    def _verificar_stock_items_impl(self, items: List[Dict],
                                    sucursal_id: str) -> List[Dict]:
        resultado = []
        for it in items:
            prod_id = it.get("producto_id")
            cantidad = to_decimal(it.get("cantidad", 0))
            if not prod_id:
                continue
            stock_row = self.db.execute(
                "SELECT stock FROM (" + CATALOG_SELECT + " WHERE p.id = :pid)",
                catalog_params(sucursal_id, pid=prod_id)).fetchone()
            stock_actual = to_decimal(stock_row[0]) if stock_row else ZERO
            falta = max(ZERO, cantidad - stock_actual)
            resultado.append({**it, "stock_actual": stock_actual, "falta": falta})
        return resultado

    # InventoryGateway impl
    def check_stock(self, items: List[Dict], sucursal_id: str) -> List[Dict]:
        return self.verificar_stock_items(items, sucursal_id)

    def create_purchase_order(self, producto_id: str, cantidad: Decimal,
                              sucursal_id: str, notas: str = "") -> Optional[int]:
        return self.generar_orden_compra(producto_id, cantidad, sucursal_id, notas)

    def generar_orden_compra(self, producto_id: str, cantidad: Decimal,
                              sucursal_id: str,
                              notas: str = "OC automática desde WA") -> Optional[int]:
        return self.inventory_gateway.create_purchase_order(producto_id, cantidad, sucursal_id, notas)

    def _generar_orden_compra_impl(self, producto_id: str, cantidad: Decimal,
                                   sucursal_id: str,
                                   notas: str = "OC automática desde WA") -> Optional[int]:
        if self._use_api:
            try:
                data = self._api_post("/api/v1/ordenes-compra", {
                    "producto_id": producto_id, "cantidad": cantidad,
                    "sucursal_id": sucursal_id, "notas": notas,
                })
                return data["orden_id"]
            except Exception as exc:
                self._handle_api_write_failure("generar_orden_compra", exc)

        self._assert_sqlite_write_allowed("generar_orden_compra")
        # Fallback SQLite — usado cuando ERP_API_URL no está configurado.
        # Endpoint REST disponible: POST /api/v1/ordenes-compra
        try:
            # Proveedor preferido: `supplier_products.preferred` (Compras).
            prod = self.db.execute(
                "SELECT p.name AS nombre, ("
                " SELECT sp.supplier_id FROM supplier_products sp"
                " WHERE sp.product_id = p.id AND sp.preferred = 1 AND sp.active = 1"
                " LIMIT 1) AS proveedor_id FROM products p WHERE p.id=?",
                (producto_id,)
            ).fetchone()
            if not prod:
                return None

            proveedor_id = prod["proveedor_id"] if prod["proveedor_id"] else None
            cursor = self.db.execute("""
                INSERT INTO ordenes_compra (
                    producto_id, proveedor_id, cantidad, estado,
                    sucursal_id, notas, fecha_creacion
                ) VALUES (?, ?, ?, 'pendiente', ?, ?, datetime('now'))
            """, (producto_id, proveedor_id, cantidad, sucursal_id, notas))
            self.db.commit()
            return cursor.lastrowid
        except Exception as e:
            logger.warning("generar_orden_compra: %s", e)
            return None

    # ── Programar delivery ────────────────────────────────────────────────────

    # DeliveryGateway impl
    def schedule(self, venta_id: str, direccion: str,
                 fecha_entrega: str = "", telefono_cliente: str = "") -> bool:
        return self.programar_delivery(venta_id, direccion,
                                       fecha_entrega, telefono_cliente)

    def programar_delivery(self, venta_id: str, direccion: str,
                            fecha_entrega: str = "",
                            telefono_cliente: str = "") -> bool:
        return self.delivery_gateway.schedule(venta_id, direccion, fecha_entrega, telefono_cliente)

    def _programar_delivery_impl(self, venta_id: str, direccion: str,
                                 fecha_entrega: str = "",
                                 telefono_cliente: str = "") -> bool:
        if self._use_api:
            try:
                self._api_patch(
                    f"/api/v1/pedidos/{venta_id}/estado",
                    estado="confirmado",
                    notas=f"delivery:{direccion}",
                )
                # Fallthrough to also update delivery fields via DB
            except Exception as exc:
                self._handle_api_write_failure("programar_delivery", exc)

        self._assert_sqlite_write_allowed("programar_delivery")
        try:
            self.db.execute("""
                UPDATE ventas SET tipo_entrega='domicilio',
                    direccion_entrega=?,
                    fecha_entrega_programada=COALESCE(NULLIF(?,''),(datetime('now','+1 day')))
                WHERE id=?
            """, (direccion, fecha_entrega, venta_id))
            self.db.commit()
            return True
        except Exception as e:
            logger.warning("programar_delivery: %s", e)
            return False

    # ── Compras / OC staff phones ─────────────────────────────────────────────

    def get_compras_phones(self, sucursal_id: str) -> List[str]:
        rows = self.db.execute("""
            SELECT COALESCE(telefono, '') as tel
            FROM configuraciones
            WHERE clave LIKE 'tel_compras%' AND COALESCE(valor,'') != ''
        """).fetchall()
        if rows:
            return [r[0] for r in rows if r[0]]
        return self.get_staff_phones(sucursal_id, rol="compras")
