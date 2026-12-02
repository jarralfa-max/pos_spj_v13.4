"""480 — Registro por WhatsApp con aviso de privacidad aceptado (SDLC-WA-034).

Decisión del responsable (2026-12-01): aviso simplificado `AP-WA-v1` con enlace
al integral; la razón social y el enlace vienen de la configuración de la
empresa. Esta migración:

* agrega `company_profiles.privacy_notice_url` (el enlace al aviso integral; se
  captura en Configuración → Empresa);
* agrega a los permisos mínimos de la identidad de servicio `whatsapp-channel`
  (440) los de alta de cliente, su dirección y la captura del consentimiento:
  el canal ya no inserta en `clientes`, llama a los casos de uso de Clientes y
  de Privacidad.

Idempotente; sin `company_profiles` o sin la identidad no hace esa parte.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("spj.migrations.480")

PERMISOS = (
    "CLIENTES.crear",
    "CLIENTES.direccion.crear",
    "CLIENTES.consentimiento.capturar",
)


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    if _tabla(conn, "company_profiles"):
        columnas = {r[1] for r in conn.execute("PRAGMA table_info(company_profiles)")}
        if "privacy_notice_url" not in columnas:
            conn.execute("ALTER TABLE company_profiles ADD COLUMN privacy_notice_url TEXT")
    if _tabla(conn, "service_identities"):
        fila = conn.execute("SELECT id, permissions_json FROM service_identities"
                            " WHERE service_code='whatsapp-channel' AND status='ACTIVE'"
                            ).fetchone()
        if fila is not None:
            permisos = list(json.loads(fila[1] or "[]"))
            faltan = [p for p in PERMISOS if p not in permisos]
            if faltan:
                conn.execute("UPDATE service_identities SET permissions_json=? WHERE id=?",
                             (json.dumps(permisos + faltan), fila[0]))
    conn.commit()
    logger.info("480: aviso de privacidad del canal WhatsApp listo.")


up = run
