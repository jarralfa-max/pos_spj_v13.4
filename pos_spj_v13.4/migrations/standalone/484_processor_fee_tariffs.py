"""484 — tarifas del procesador por medio de cobro y plazo (SDLC-PAY-018, fase C).

Respuesta del responsable (2026-12-01): una tarifa por medio de cobro (Point,
enlace de pago, QR) y plazo de liberación, capturada en Parámetros; sólo estima.
Registra el parámetro `payments.processor_fee_tariffs` (objeto vacío: ninguna
tarifa inventada) en el catálogo gobernado. Las claves de la 482
(`payments.processor_fee_percent/_fixed/_vat_percent`) se conservan como tarifa
general de compatibilidad. Idempotente; sin tablas de gobierno no hace nada.
"""

from __future__ import annotations


def run(conn) -> None:
    hay = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'"
                       " AND name='configuration_definitions'").fetchone()
    if hay is not None:
        from backend.application.settings.catalog import sync_configuration_catalog

        sync_configuration_catalog(conn)
    conn.commit()


up = run
