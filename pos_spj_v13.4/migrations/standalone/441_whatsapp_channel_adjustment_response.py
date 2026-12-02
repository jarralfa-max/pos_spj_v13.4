"""441 — El canal WhatsApp registra la respuesta del cliente a un ajuste de peso (SDLC-WA-029).

Agrega `DELIVERY.aprobacion_cliente.registrar` a los permisos mínimos de la
identidad de servicio `whatsapp-channel` (tabla propia, migración 440). Es el
permiso de registrar la respuesta del PROPIO cliente; la sobrescritura del
empleado (`DELIVERY.aprobacion_cliente.sobrescribir`) no se le da al canal.
Idempotente; si la identidad no existe o está revocada no hace nada.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("spj.migrations.441")

PERMISO = "DELIVERY.aprobacion_cliente.registrar"


def run(conn) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'"
                    " AND name='service_identities'").fetchone() is None:
        return
    fila = conn.execute("SELECT id, permissions_json FROM service_identities"
                        " WHERE service_code='whatsapp-channel' AND status='ACTIVE'").fetchone()
    if fila is None:
        return
    permisos = list(json.loads(fila[1] or "[]"))
    if PERMISO not in permisos:
        permisos.append(PERMISO)
        conn.execute("UPDATE service_identities SET permissions_json=? WHERE id=?",
                     (json.dumps(permisos), fila[0]))
    conn.commit()
    logger.info("441: %s en la identidad del canal WhatsApp.", PERMISO)


up = run
