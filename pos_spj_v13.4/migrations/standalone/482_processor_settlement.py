"""482 — liquidación del procesador de pagos y cobros de la 1120 a la 1115
(SDLC-PAY-004 → SDLC-PAY-018, decisión del responsable 2026-12-01).

1. Perfil contable `PROCESSOR_SETTLEMENT` (comisión 6140, IVA acreditable 1170)
   para bases ya sembradas: `finance_bootstrap` no toca un catálogo existente.
2. Parámetros de la tarifa del procesador (`payments.processor_fee_*`) en el
   catálogo gobernado.
3. Cobros con tarjeta/procesador que quedaron en la 1120 (antes de `4fb14341`):
   se trasladan a la 1115 con un asiento de ajuste balanceado por sucursal y
   moneda (`ReclassifyProcessorClearingUseCase`), sin tocar los renglones
   originales. En una base sin esos renglones (desarrollo, y la copia de la base
   real medida por la 385) no hace nada.

Idempotente. Sin catálogo contable sembrado sólo hace el paso 2.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.482")


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    if _tabla(conn, "configuration_definitions"):
        from backend.application.settings.catalog import sync_configuration_catalog

        sync_configuration_catalog(conn)
    if not (_tabla(conn, "accounts") and _tabla(conn, "posting_profiles")):
        conn.commit()
        return
    cuentas = dict(conn.execute(
        "SELECT code, id FROM accounts WHERE code IN ('6140','1170')").fetchall())
    if len(cuentas) == 2 and conn.execute(
            "SELECT 1 FROM posting_profiles WHERE profile_key='PROCESSOR_SETTLEMENT'"
    ).fetchone() is None:
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        desde = conn.execute("SELECT MIN(effective_from) FROM posting_profiles").fetchone()[0]
        conn.execute(
            "INSERT INTO posting_profiles (id, profile_key, description, accounts_json,"
            " effective_from, active, created_at, updated_at)"
            " VALUES (?,'PROCESSOR_SETTLEMENT','Liquidación del procesador de pagos',?,?,1,?,?)",
            (new_uuid(), json.dumps({"expense_account_id": cuentas["6140"],
                                     "tax_account_id": cuentas["1170"]}),
             desde or ahora[:10], ahora, ahora))
    conn.commit()

    if _tabla(conn, "journal_lines"):
        from backend.application.use_cases.finance.reclassify_processor_clearing_use_case import (
            ReclassifyProcessorClearingUseCase,
            processor_balances_in_clearing,
        )
        pendientes = processor_balances_in_clearing(conn)
        if pendientes:
            asientos = ReclassifyProcessorClearingUseCase().execute(
                conn, entry_date=date.today(), created_by="migration-482")
            logger.warning("482: %d saldos de procesador trasladados de la 1120 a la 1115: %s",
                           len(asientos), asientos)
        else:
            logger.info("482: la 1120 no tiene cobros de procesador; nada que trasladar.")
    conn.commit()


up = run
