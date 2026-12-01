"""DeliveryNotificationPolicy (master prompt ORD-26 "4. Policies") — the
single decision point for "does this delivery event need a customer
message, and/or an internal staff alert, and with what text". ORD-23 wired
two customer triggers (approval-required, ready-for-pickup) directly inline
inside their own use cases with no shared decision table; this phase adds
more triggers (dispatched, completed, failed) and, this time, centralizes
the "which event -> which message/channel" mapping here instead of
scattering another `if event == ...` per use case.

SDLC-ORD-011 (decisión del responsable 2026-11-21: «sí» se ajustan por
sucursal): la tabla de abajo es ahora el valor de FÁBRICA. Cada sucursal puede
apagar un aviso al cliente, cambiar su texto o apagar una alerta interna
(`BranchNotificationSettings`, guardado en `orders_delivery_settings` y editado
en Pedidos → Configuración). Sin ajustes guardados se comporta igual que antes.
Los destinatarios de las alertas internas ya no son textos de rol: los resuelve
el permiso `DELIVERY.alertas.ver` en la sucursal del pedido.
"""

from __future__ import annotations

import string
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from backend.domain.orders_delivery.events import DeliveryEvents
from backend.domain.orders_delivery.exceptions import InvalidDeliverySettingError

_CUSTOMER_MESSAGE_TEMPLATES: dict[str, str] = {
    DeliveryEvents.DISPATCHED: "Tu pedido {order_number} salió de la sucursal y va en camino.",
    DeliveryEvents.COMPLETED: "Tu pedido {order_number} fue entregado. ¡Gracias por tu compra!",
    DeliveryEvents.FAILED: "No pudimos entregar tu pedido {order_number}. Nos pondremos en "
                           "contacto para reprogramar.",
}

#: `notification_inbox.tipo` de la alerta interna de entrega fallida. Lo escribe
#: `RecordDeliveryAttemptUseCase` y lo leen el badge y la pantalla de Alertas:
#: si cada uno escribiera su literal, bastaría una errata para que la alerta
#: se escribiera y nadie la viera.
DELIVERY_FAILED_ALERT_TYPE = "entrega_fallida"

#: Todos los tipos de alerta interna de este contexto.
#: Un aviso al cliente que agotó sus reintentos por WhatsApp (SDLC-ORD-006).
NOTICE_FAILED_ALERT_TYPE = "aviso_cliente_fallido"
DELIVERY_ALERT_TYPES: frozenset[str] = frozenset({DELIVERY_FAILED_ALERT_TYPE,
                                                  NOTICE_FAILED_ALERT_TYPE})

_INTERNAL_ALERT_EVENTS: frozenset[str] = frozenset({
    DeliveryEvents.FAILED,
    DeliveryEvents.DRIVER_SETTLEMENT_DIFFERENCE_DETECTED,
})

# ── SDLC-ORD-011: ajustes por sucursal ────────────────────────────────────
#: Avisos al cliente que una sucursal puede apagar o redactar.
CONFIGURABLE_CUSTOMER_EVENTS: tuple[str, ...] = tuple(_CUSTOMER_MESSAGE_TEMPLATES)
#: Alertas internas que una sucursal puede apagar (las que hoy tienen emisor real).
CONFIGURABLE_ALERT_TYPES: tuple[str, ...] = (DELIVERY_FAILED_ALERT_TYPE, NOTICE_FAILED_ALERT_TYPE)
#: Únicos campos que admite una plantilla.
TEMPLATE_FIELDS: frozenset[str] = frozenset({"order_number"})
MAX_TEMPLATE_LENGTH = 500


def customer_enabled_key(event_name: str) -> str:
    return f"notice.customer.{event_name}.enabled"


def customer_template_key(event_name: str) -> str:
    return f"notice.customer.{event_name}.template"


def alert_enabled_key(alert_type: str) -> str:
    return f"notice.alert.{alert_type}.enabled"


def default_customer_template(event_name: str) -> str | None:
    return _CUSTOMER_MESSAGE_TEMPLATES.get(event_name)


def validate_template(template: str) -> str:
    """Devuelve la plantilla limpia o lanza. Vacía = volver al texto de fábrica."""
    texto = (template or "").strip()
    if len(texto) > MAX_TEMPLATE_LENGTH:
        raise InvalidDeliverySettingError(
            f"El texto del aviso no puede pasar de {MAX_TEMPLATE_LENGTH} caracteres")
    try:
        campos = {name for _, name, _, _ in string.Formatter().parse(texto) if name is not None}
    except ValueError as exc:
        raise InvalidDeliverySettingError(f"Llaves desbalanceadas en el aviso: {exc}") from exc
    desconocidos = campos - TEMPLATE_FIELDS
    if desconocidos:
        raise InvalidDeliverySettingError(
            "Campos no permitidos en el aviso: " + ", ".join(sorted(desconocidos))
            + ". Sólo se admite {order_number}.")
    return texto


@dataclass(frozen=True)
class BranchNotificationSettings:
    """Ajustes de avisos de UNA sucursal. Vacío = valores de fábrica."""
    disabled_customer_events: frozenset[str] = frozenset()
    templates: Mapping[str, str] = field(default_factory=dict)
    disabled_alert_types: frozenset[str] = frozenset()

    @classmethod
    def from_values(cls, get: Callable[[str], str | None]) -> "BranchNotificationSettings":
        """`get(clave)` lee el valor guardado (o `None`). Valores ilegibles = fábrica."""
        apagados = frozenset(e for e in CONFIGURABLE_CUSTOMER_EVENTS
                             if get(customer_enabled_key(e)) == "0")
        plantillas = {}
        for e in CONFIGURABLE_CUSTOMER_EVENTS:
            texto = get(customer_template_key(e))
            if texto and texto.strip():
                try:
                    plantillas[e] = validate_template(texto)
                except InvalidDeliverySettingError:
                    continue
        alertas = frozenset(a for a in CONFIGURABLE_ALERT_TYPES if get(alert_enabled_key(a)) == "0")
        return cls(apagados, plantillas, alertas)

    def customer_enabled(self, event_name: str) -> bool:
        return event_name not in self.disabled_customer_events

    def customer_template(self, event_name: str) -> str | None:
        return self.templates.get(event_name) or default_customer_template(event_name)

    def alert_enabled(self, alert_type: str) -> bool:
        return alert_type not in self.disabled_alert_types


class DeliveryNotificationPolicy:
    @staticmethod
    def customer_message(event_name: str, settings: BranchNotificationSettings | None = None,
                         **context: str) -> str | None:
        """Returns the customer-facing WhatsApp text for `event_name`, or
        `None` if this event has no customer message (most events don't —
        only the ones a customer would actually want to know about) or the
        branch turned it off (SDLC-ORD-011)."""
        settings = settings or BranchNotificationSettings()
        if not settings.customer_enabled(event_name):
            return None
        template = settings.customer_template(event_name)
        if template is None:
            return None
        return template.format(**context)

    @staticmethod
    def requires_internal_alert(event_name: str) -> bool:
        """Whether branch/ops staff should get an in-app alert for this
        event — currently only failures and money-reconciliation
        differences, the two classes of event that need a HUMAN to act,
        not just a customer FYI."""
        return event_name in _INTERNAL_ALERT_EVENTS
