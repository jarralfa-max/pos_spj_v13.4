# infrastructure/webhooks/delivery_ledger.py — SDLC-WA-010
"""
Registro de entregas de los webhooks (Meta y Mercado Pago) contra
`whatsapp_webhook_deliveries` y `whatsapp_webhook_rejections` (migración 490).

- `claim()` registra una entrega por el SHA-256 de su cuerpo y el id del evento
  del proveedor. El UNIQUE (proveedor, hash) es el reclamo: si el cuerpo ya se
  aceptó, es una repetición y no se procesa (devuelve `None`).
- `release()` suelta el reclamo de una entrega cuyo procesamiento falló, para
  que el reintento del proveedor sí se procese (mismo criterio que
  `ConversationStore.forget_message`, SDLC-WA-006).
- `record_rejection()` deja cada intento rechazado consultable: proveedor,
  motivo, IP, hash del cuerpo e id del evento. Nunca el cuerpo ni secretos.
- `count_rejections()` es el contador por ventana de tiempo para alertas.

Meta no firma un timestamp (`X-Hub-Signature-256` sólo cubre el cuerpo), así
que la defensa contra el reenvío es este registro, no una ventana de tiempo.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from backend.shared.ids import new_uuid

logger = logging.getLogger("wa.webhook.ledger")

META = "meta"
MERCADOPAGO = "mercadopago"

REASON_INVALID_SIGNATURE = "invalid_signature"
REASON_UNSIGNED = "unsigned_rejected"
REASON_REPLAY = "replay"


def payload_sha256(body: bytes) -> str:
    return hashlib.sha256(body or b"").hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def meta_event_id(data) -> Optional[str]:
    """Id del evento de Meta: los `id` de los mensajes y estados del lote."""
    ids = []
    try:
        for entry in (data or {}).get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                for item in (value.get("messages") or []) + (value.get("statuses") or []):
                    if item.get("id"):
                        ids.append(str(item["id"]))
    except AttributeError:
        return None
    return ",".join(ids) or None


class WebhookDeliveryLedger:
    def __init__(self, conn) -> None:
        self._conn = conn

    def claim(self, provider: str, body: bytes, provider_event_id: Optional[str]) -> Optional[str]:
        """Id de la entrega registrada, o `None` si el cuerpo ya se aceptó."""
        delivery_id = new_uuid()
        try:
            self._conn.execute(
                "INSERT INTO whatsapp_webhook_deliveries "
                "(id, provider, payload_sha256, provider_event_id, received_at) VALUES (?,?,?,?,?)",
                (delivery_id, provider, payload_sha256(body), provider_event_id, _now_iso()))
            self._conn.commit()
        except sqlite3.IntegrityError:
            self._conn.rollback()
            return None
        return delivery_id

    def release(self, delivery_id: Optional[str]) -> None:
        if not delivery_id:
            return
        self._conn.execute("DELETE FROM whatsapp_webhook_deliveries WHERE id=?", (delivery_id,))
        self._conn.commit()

    def record_rejection(self, provider: str, reason: str, *, body: bytes = b"",
                         client_host: str = "?", provider_event_id: Optional[str] = None) -> None:
        """Nunca debe tumbar la respuesta del webhook: si no se puede escribir,
        queda en el log con el mismo detalle."""
        try:
            self._conn.execute(
                "INSERT INTO whatsapp_webhook_rejections "
                "(id, provider, reason, client_host, payload_sha256, provider_event_id, received_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (new_uuid(), provider, reason, client_host, payload_sha256(body),
                 provider_event_id, _now_iso()))
            self._conn.commit()
        except sqlite3.Error:
            logger.exception("No se pudo registrar el intento rechazado del webhook %s (%s) desde %s",
                             provider, reason, client_host)

    def count_rejections(self, provider: str, *, since: datetime) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM whatsapp_webhook_rejections WHERE provider=? AND received_at >= ?",
            (provider, since.astimezone(timezone.utc).isoformat())).fetchone()
        return int(row[0] or 0)
