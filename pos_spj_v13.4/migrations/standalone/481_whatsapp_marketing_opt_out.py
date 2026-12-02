"""481 — Baja de promociones por WhatsApp (SDLC-WA-035).

Decisión del responsable (2026-12-01): la baja es sólo de marketing y se
registra por los casos de uso de Privacidad (retirar el consentimiento
MARKETING, con auditoría). La identidad de servicio `whatsapp-channel` (440)
necesita retirar y consultar consentimientos. Sin esquema nuevo. Idempotente; sin
la identidad no hace nada.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("spj.migrations.481")

PERMISOS = ("CLIENTES.consentimiento.retirar", "CLIENTES.consentimiento.ver")


def run(conn) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'"
                    " AND name='service_identities'").fetchone() is None:
        return
    fila = conn.execute("SELECT id, permissions_json FROM service_identities"
                        " WHERE service_code='whatsapp-channel' AND status='ACTIVE'").fetchone()
    if fila is None:
        return
    permisos = list(json.loads(fila[1] or "[]"))
    faltan = [p for p in PERMISOS if p not in permisos]
    if faltan:
        conn.execute("UPDATE service_identities SET permissions_json=? WHERE id=?",
                     (json.dumps(permisos + faltan), fila[0]))
    conn.commit()
    logger.info("481: baja de promociones del canal WhatsApp lista.")


up = run
