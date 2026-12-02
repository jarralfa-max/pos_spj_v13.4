"""Contrato ERP ↔ canal WhatsApp (SDLC-WA-003).

El microservicio llamaba `/api/v1/pedidos`, `/api/v1/cotizaciones`… que el ERP
nunca montó, y en producción (escritura SQLite bloqueada) ningún pedido por
WhatsApp podía crearse. Este flujo es el único camino de escritura del canal:

* autentica la solicitud con la identidad de servicio (SDLC-WA-009); el actor
  que registran los casos de uso es el id de esa identidad, con SÓLO sus
  permisos mínimos;
* el pedido nace en `customer_orders` por `CaptureOrderUseCase` (decisión
  2026-11-02: `customer_orders`, no `ventas` `pendiente_wa`), que tarifica en el
  servidor: el precio que traiga el canal no se usa;
* la cotización nace por `CreateQuoteUseCase` (Quotes), que también tarifica;
* los ids los genera el dueño del dato (UUIDv7) y la idempotencia es el
  `operation_id` que manda el canal.

El cliente del canal todavía es el de `clientes` (legacy): se traduce al maestro
`customers` con el puente oficial (`ResolveLegacyCustomerUseCase`). Unificar los
maestros es SDLC-CRM-003.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Mapping

from backend.application.orders_delivery.authorization import OrdersDeliveryAuthorizationPolicy
from backend.application.orders_delivery.use_cases.capture_order_use_cases import (
    CaptureOrderUseCase,
)
from backend.application.quotes.authorization import QuotesAuthorizationPolicy
from backend.application.quotes.use_cases.quote_use_cases import CreateQuoteUseCase
from backend.domain.orders_delivery.enums import FulfillmentType, OrderChannel
from backend.security.service_identity import (
    ServiceActor,
    ServiceIdentityAuthenticator,
    ServiceIdentityPermissionChecker,
    SqliteServiceIdentityRepository,
)

#: Modalidad de entrega que usa la conversación → modalidad canónica de Pedidos.
FULFILLMENT_BY_CHANNEL = {
    "sucursal": FulfillmentType.PICKUP,
    "recoger": FulfillmentType.PICKUP,
    "domicilio": FulfillmentType.HOME_DELIVERY,
}

#: Vigencia de una cotización pedida por WhatsApp cuando el canal no manda fecha.
DEFAULT_QUOTE_VALIDITY_DAYS = 7


class ChannelRequestError(ValueError):
    """La solicitud del canal no cumple el contrato (400)."""


class ChannelOperationRejected(Exception):
    """El caso de uso rechazó la operación; lleva su código y mensaje."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _texto(payload: Mapping[str, Any], *claves: str) -> str:
    for clave in claves:
        valor = payload.get(clave)
        if valor not in (None, ""):
            return str(valor).strip()
    return ""


def _decimal_str(valor) -> str:
    return str(Decimal(str(valor)))


class WhatsAppChannelWorkflow:
    def __init__(self, connection, secret_gateway, *, today=date.today) -> None:
        self._conn = connection
        self._secrets = secret_gateway
        self._today = today

    # ── autenticación ────────────────────────────────────────────────────
    def _repo(self) -> SqliteServiceIdentityRepository:
        return SqliteServiceIdentityRepository(self._conn)

    def authenticate(self, *, method: str, path: str, headers, body: bytes) -> ServiceActor:
        return ServiceIdentityAuthenticator(self._repo(), self._secrets).authenticate(
            method=method, path=path, headers=headers, body=body)

    # ── clientes ─────────────────────────────────────────────────────────
    def _canonical_customer(self, cliente_id: str) -> str | None:
        """`customers.id` del cliente del canal: el mismo id si ya es del
        maestro; si es de `clientes` (legacy), su puente oficial."""
        if not cliente_id or cliente_id == "0":   # el flujo manda 0 sin cliente
            return None
        from backend.application.customers.use_cases.legacy_customer_bridge_use_cases import (
            ResolveLegacyCustomerUseCase,
        )
        from backend.infrastructure.db.repositories.customers.unit_of_work import (
            CustomerUnitOfWork,
        )
        if CustomerUnitOfWork(self._conn).customers.get(cliente_id) is not None:
            return cliente_id
        # Revisión del lote: el puente oficial crea un cliente aunque el id legacy
        # no exista; un id inventado por el canal no debe crear clientes.
        if self._conn.execute("SELECT 1 FROM clientes WHERE id=?",
                              (cliente_id,)).fetchone() is None:
            raise ChannelRequestError("El cliente no existe")
        return ResolveLegacyCustomerUseCase().execute(
            self._conn, legacy_customer_id=cliente_id, source="whatsapp")

    # ── aviso de privacidad y registro (SDLC-WA-034) ──────────────────────
    def _company_profile(self):
        from backend.infrastructure.db.repositories.settings.company_profile_repository import (
            SqliteCompanyProfileRepository,
        )
        activos = SqliteCompanyProfileRepository(self._conn).list_active()
        return activos[0] if activos else None

    def privacy_notice(self) -> dict:
        """El aviso simplificado vigente con la razón social y el enlace de la
        empresa. Sin esos datos configurados el registro no procede (422)."""
        from backend.domain.customer_privacy.privacy_notice import (
            WHATSAPP_PRIVACY_NOTICE,
            PrivacyNoticeNotConfiguredError,
        )
        perfil = self._company_profile()
        razon = perfil.legal_name if perfil else ""
        enlace = (perfil.privacy_notice_url or "") if perfil else ""
        try:
            texto = WHATSAPP_PRIVACY_NOTICE.render(legal_name=razon, full_notice_url=enlace)
        except PrivacyNoticeNotConfiguredError as exc:
            raise ChannelOperationRejected("PRIVACY_NOTICE_NOT_CONFIGURED", str(exc)) from None
        return {"version": WHATSAPP_PRIVACY_NOTICE.code,
                "vigente_desde": WHATSAPP_PRIVACY_NOTICE.effective_from.isoformat(),
                "texto": texto, "enlace": enlace}

    def register_customer(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        """Alta por WhatsApp SÓLO con el aviso aceptado: crea el cliente con el
        caso de uso de Clientes (y su dirección), guarda el consentimiento
        `PRIVACY_NOTICE` con la versión aceptada y vincula la identidad del
        canal. Reintentar con el mismo `operation_id` no duplica nada."""
        from backend.application.customer_privacy.use_cases.consent_use_cases import (
            CaptureConsentUseCase,
        )
        from backend.application.customers.authorization import CustomerAuthorizationPolicy
        from backend.application.customers.use_cases.address_use_cases import (
            AddCustomerAddressUseCase,
        )
        from backend.application.customers.use_cases.lifecycle_use_cases import (
            CreateCustomerUseCase,
        )
        from backend.domain.customer_privacy.privacy_notice import WHATSAPP_PRIVACY_NOTICE
        from backend.infrastructure.db.repositories.whatsapp_channel.identity_link_repository import (
            SqliteWhatsAppIdentityLinkRepository,
            normalized_phone,
        )

        operation_id = _texto(payload, "operation_id")
        telefono = normalized_phone(_texto(payload, "telefono"))
        nombre = _texto(payload, "nombre")
        direccion = _texto(payload, "direccion")
        version = _texto(payload, "aviso_version")
        if not operation_id or not telefono or len(nombre) < 2:
            raise ChannelRequestError("Faltan operation_id, telefono o nombre")
        if payload.get("acepta_aviso") is not True:
            raise ChannelRequestError("Sin aceptar el aviso de privacidad no se registra al cliente")
        vigente = self.privacy_notice()   # también exige razón social y enlace
        if version != vigente["version"]:
            raise ChannelRequestError(
                f"Aviso aceptado «{version}» no es el vigente «{vigente['version']}»")

        vinculos = SqliteWhatsAppIdentityLinkRepository(self._conn)
        politica = CustomerAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        cliente = vinculos.customer_for_phone(telefono)
        if cliente is None:
            alta = CreateCustomerUseCase(politica).execute(
                self._conn, actor_user_id=actor.identity_id, display_name=nombre,
                operation_id=operation_id, source="WHATSAPP", phone_e164=f"+{telefono}")
            if not alta.success:
                raise ChannelOperationRejected(alta.error_code or "REJECTED", alta.message)
            cliente = alta.entity_id
            if direccion:
                domicilio = AddCustomerAddressUseCase(politica).execute(
                    self._conn, actor_user_id=actor.identity_id, customer_id=cliente,
                    street=direccion, operation_id=operation_id, is_default=True)
                if not domicilio.success:
                    raise ChannelOperationRejected(domicilio.error_code or "REJECTED",
                                                   domicilio.message)
        consentimiento = CaptureConsentUseCase(politica).execute(
            self._conn, actor_user_id=actor.identity_id, customer_id=cliente,
            consent_type="PRIVACY_NOTICE", operation_id=operation_id, channel="WHATSAPP",
            evidence_reference=WHATSAPP_PRIVACY_NOTICE.evidence(
                channel_reference=f"whatsapp:+{telefono}"))
        if not consentimiento.success:
            raise ChannelOperationRejected(consentimiento.error_code or "REJECTED",
                                           consentimiento.message)
        vinculos.link(phone=telefono, customer_id=cliente)
        self._conn.commit()
        return {"cliente_id": cliente, "nombre": nombre, "aviso_version": vigente["version"]}

    # ── promociones: baja, alta y estado (SDLC-WA-035) ───────────────────
    def _customer_by_phone(self, telefono: str) -> str | None:
        """El cliente del maestro para ese número: el vínculo del canal o el puente
        de un cliente legacy con ese teléfono exacto. Sólo lectura."""
        from backend.infrastructure.db.repositories.whatsapp_channel.identity_link_repository import (
            SqliteWhatsAppIdentityLinkRepository,
            normalized_phone,
        )
        cliente = SqliteWhatsAppIdentityLinkRepository(self._conn).customer_for_phone(telefono)
        if cliente:
            return cliente
        digitos = normalized_phone(telefono)
        for fila in self._conn.execute(
                "SELECT c.id, l.telefono FROM customers c JOIN clientes l"
                " ON l.id = c.legacy_customer_id WHERE l.telefono IS NOT NULL").fetchall():
            if normalized_phone(fila[1]) == digitos:
                return str(fila[0])
        return None

    def marketing_opt_out(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        """Baja SÓLO de marketing (decisión 2026-12-01): retira el consentimiento
        MARKETING por el caso de uso de Privacidad, que audita. Los mensajes
        transaccionales siguen llegando."""
        from backend.application.customer_privacy.use_cases.consent_use_cases import (
            OptOutConsentUseCase,
        )
        from backend.application.customers.authorization import CustomerAuthorizationPolicy

        operation_id = _texto(payload, "operation_id")
        telefono = _texto(payload, "telefono")
        origen = _texto(payload, "origen") or "palabra de baja"
        if not operation_id or not telefono:
            raise ChannelRequestError("Faltan operation_id o telefono")
        cliente = self._customer_by_phone(telefono)
        if cliente is None:
            # No registrado: no hay datos suyos que marcar y nunca recibe marketing
            # (no tiene consentimiento); la baja se confirma igual.
            return {"registrado": False, "marketing_permitido": False}
        politica = CustomerAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        resultado = OptOutConsentUseCase(politica).execute(
            self._conn, actor_user_id=actor.identity_id, customer_id=cliente,
            consent_type="MARKETING", reason=f"WhatsApp: {origen}",
            operation_id=operation_id, channel="WHATSAPP")
        if not resultado.success:
            raise ChannelOperationRejected(resultado.error_code or "REJECTED", resultado.message)
        return {"registrado": True, "marketing_permitido": False}

    def marketing_opt_in(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        from backend.application.customer_privacy.use_cases.consent_use_cases import (
            CaptureConsentUseCase,
        )
        from backend.application.customers.authorization import CustomerAuthorizationPolicy

        operation_id = _texto(payload, "operation_id")
        telefono = _texto(payload, "telefono")
        if not operation_id or not telefono:
            raise ChannelRequestError("Faltan operation_id o telefono")
        cliente = self._customer_by_phone(telefono)
        if cliente is None:
            return {"registrado": False, "marketing_permitido": False}
        politica = CustomerAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        resultado = CaptureConsentUseCase(politica).execute(
            self._conn, actor_user_id=actor.identity_id, customer_id=cliente,
            consent_type="MARKETING", operation_id=operation_id, channel="WHATSAPP",
            evidence_reference=f"whatsapp:{_texto(payload, 'origen') or 'ALTA'}")
        if not resultado.success:
            raise ChannelOperationRejected(resultado.error_code or "REJECTED", resultado.message)
        return {"registrado": True, "marketing_permitido": True}

    def marketing_status(self, telefono: str) -> dict:
        """¿Se le puede mandar marketing? Sólo con MARKETING vigente y sin
        WHATSAPP retirado. Sin cliente o sin registro: no."""
        from backend.infrastructure.db.repositories.customer_privacy.customer_consent_repository import (
            CustomerConsentRepository,
        )
        if not telefono:
            raise ChannelRequestError("Falta telefono")
        cliente = self._customer_by_phone(telefono)
        if cliente is None:
            return {"registrado": False, "marketing_permitido": False}
        repo = CustomerConsentRepository(self._conn)
        marketing = repo.get_latest(cliente, "MARKETING")
        canal = repo.get_latest(cliente, "WHATSAPP")
        permitido = bool(marketing and marketing.effective_status().value == "GRANTED"
                         and not (canal and canal.status.value == "WITHDRAWN"))
        return {"registrado": True, "marketing_permitido": permitido}

    # ── pedidos ──────────────────────────────────────────────────────────
    def create_order(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        operation_id = _texto(payload, "operation_id")
        sucursal = _texto(payload, "sucursal_id")
        if not operation_id or not sucursal:
            raise ChannelRequestError("Faltan operation_id o sucursal_id")
        modalidad = FULFILLMENT_BY_CHANNEL.get(_texto(payload, "tipo_entrega").lower())
        if modalidad is None:
            raise ChannelRequestError("tipo_entrega desconocido")
        lineas = [{"product_id": _texto(it, "producto_id", "product_id"),
                   "quantity": _decimal_str(it.get("cantidad", it.get("quantity")))}
                  for it in (payload.get("items") or [])]
        direccion = payload.get("direccion")
        if isinstance(direccion, str):
            direccion = {"street": direccion} if direccion.strip() else None
        cliente = self._canonical_customer(_texto(payload, "cliente_id"))
        politica = OrdersDeliveryAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        resultado = CaptureOrderUseCase(politica).execute(
            self._conn, branch_id=sucursal, channel=OrderChannel.WHATSAPP,
            fulfillment_type=modalidad, lines=lineas, actor_user_id=actor.identity_id,
            operation_id=operation_id, contact_name=_texto(payload, "contacto_nombre") or None,
            contact_phone=_texto(payload, "contacto_telefono") or None,
            address=direccion, customer_id=cliente)
        if not resultado.success:
            raise ChannelOperationRejected(resultado.error_code or "REJECTED", resultado.message)
        pedido = resultado.data["order"]
        return {
            "pedido_id": pedido.id,
            "folio": pedido.order_number or pedido.id,
            "estado": pedido.status,
            "total": str(pedido.grand_total),
            "items": [{
                "producto_id": linea.product_id,
                "cantidad": str(linea.requested_quantity if linea.requested_quantity is not None
                                else linea.requested_weight),
                "precio_unitario": str(linea.unit_price_snapshot),
                "subtotal": str(linea.requested_subtotal),
            } for linea in pedido.lines],
        }

    # ── ajuste de peso: respuesta del cliente (SDLC-WA-029) ───────────────
    def respond_weight_adjustment(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        from backend.application.orders_delivery.use_cases.catch_weight_use_cases import (
            RecordCustomerAdjustmentResponseUseCase,
        )
        operation_id = _texto(payload, "operation_id")
        telefono = _texto(payload, "telefono")
        if not operation_id or not telefono or not isinstance(payload.get("acepta"), bool):
            raise ChannelRequestError("Faltan operation_id, telefono o acepta (booleano)")
        politica = OrdersDeliveryAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        resultado = RecordCustomerAdjustmentResponseUseCase(politica).execute(
            self._conn, contact_phone=telefono, accepted=payload["acepta"],
            actor_user_id=actor.identity_id, operation_id=operation_id)
        if not resultado.success:
            raise ChannelOperationRejected(resultado.error_code or "REJECTED", resultado.message)
        pedido = resultado.data["order"]
        return {"pedido_id": pedido.id, "folio": pedido.order_number or pedido.id,
                "resultado": resultado.data["outcome"], "total": str(pedido.grand_total)}

    # ── cotizaciones ─────────────────────────────────────────────────────
    def create_quote(self, actor: ServiceActor, payload: Mapping[str, Any]) -> dict:
        operation_id = _texto(payload, "operation_id")
        sucursal = _texto(payload, "sucursal_id")
        if not operation_id or not sucursal:
            raise ChannelRequestError("Faltan operation_id o sucursal_id")
        vigencia = _texto(payload, "valid_until") or (
            self._today() + timedelta(days=DEFAULT_QUOTE_VALIDITY_DAYS)).isoformat()
        lineas = [{"product_id": _texto(it, "producto_id", "product_id"),
                   "quantity": _decimal_str(it.get("cantidad", it.get("quantity")))}
                  for it in (payload.get("items") or [])]
        cliente = self._canonical_customer(_texto(payload, "cliente_id"))
        politica = QuotesAuthorizationPolicy(ServiceIdentityPermissionChecker(self._repo()))
        resultado = CreateQuoteUseCase(politica).execute(
            self._conn, actor_user_id=actor.identity_id, operation_id=operation_id,
            branch_id=sucursal, valid_until=vigencia, customer_id=cliente,
            notes=_texto(payload, "notas"), lines=lineas)
        if not resultado.success:
            raise ChannelOperationRejected(resultado.error_code or "REJECTED", resultado.message)
        from backend.infrastructure.db.repositories.quotes.unit_of_work import QuotesUnitOfWork
        cotizacion = QuotesUnitOfWork(self._conn).quotes.get(resultado.entity_id)
        return {
            "cotizacion_id": cotizacion.id,
            "folio": cotizacion.quote_number,
            "total": str(cotizacion.total),
            "valid_until": cotizacion.valid_until.isoformat(),
            "items": [{
                "producto_id": linea.product_id, "cantidad": str(linea.quantity),
                "precio_unitario": str(linea.unit_price), "subtotal": str(linea.line_total),
            } for linea in cotizacion.lines],
        }
