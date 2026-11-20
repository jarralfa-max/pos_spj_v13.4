"""SDLC-CRM-001 — qué pasa con el crédito cuando un cliente se fusiona en otro.

Antes la fusión de Clientes escribía ``customer_credit_profiles`` directo y
cerraba el perfil AUTHORIZED del fusionado sin mirar su saldo. Ahora Clientes
llama a este caso de uso (su puerto hacia Crédito) dentro de la misma
transacción de la fusión:

* el superviviente no tiene perfil → hereda el del fusionado;
* ambos tienen y el fusionado NO debe nada → el del fusionado se cierra;
* decisión del responsable 2026-11-19: ANTES de lo anterior, las CxC abiertas
  del fusionado pasan al superviviente por el caso de uso de Finanzas
  (``TransferCustomerReceivablesUseCase``), con asiento balanceado entre las
  dimensiones de cliente de la cuenta de clientes. Así el fusionado ya no
  debe y su perfil se puede cerrar;
* si aun así el fusionado debe (deuda histórica de ``cuentas_por_cobrar``, que
  ya nadie escribe), su perfil NO se cierra: esa deuda sigue contando para el
  superviviente por ``CustomerIdentityResolver``.

Deja rastro en ``customer_credit_audit_log`` y, por CxC, en la auditoría de
Finanzas.
"""

from __future__ import annotations

import json

from backend.application.customer_credit.result import CustomerCreditResult
from backend.infrastructure.db.repositories.customer_credit.unit_of_work import (
    CustomerCreditUnitOfWork,
)

_ACTION = "CUSTOMER_CREDIT_MERGED"
_LIMIT_REVIEW = "CUSTOMER_CREDIT_LIMIT_REVIEW_REQUIRED"


class ConsolidateCreditOnCustomerMergeUseCase:
    """Sin permiso propio: lo invoca la fusión, que ya exigió la autorización
    en caliente de ``CLIENTES.duplicados.fusionar``."""

    def execute(self, connection, *, merged_customer_id: str, master_customer_id: str,
                actor_user_id: str, operation_id: str) -> CustomerCreditResult:
        from backend.domain.finance.exceptions import FinanceDomainError
        try:
            moved = _transfer_receivables(connection, merged_customer_id, master_customer_id,
                                          actor_user_id, operation_id)
        except FinanceDomainError as exc:
            # Sin traspaso no hay fusión: la deuda no puede quedar a medio mover.
            return CustomerCreditResult.fail(
                f"No se pudieron traspasar las cuentas por cobrar del cliente fusionado: {exc}",
                "FINANCE", operation_id=operation_id)
        transferred = (f"; {len(moved)} CxC traspasadas al superviviente" if moved else "")
        if not _table_exists(connection, "customer_credit_profiles"):
            return CustomerCreditResult.ok("sin crédito" + transferred, operation_id=operation_id,
                                           receivables=moved)
        with CustomerCreditUnitOfWork(connection) as uow:
            merged = uow.profiles.get_by_customer_id(merged_customer_id)
            if merged is None:
                return CustomerCreditResult.ok("sin crédito" + transferred,
                                               operation_id=operation_id, receivables=moved)
            master = uow.profiles.get_by_customer_id(master_customer_id)
            if master is None:
                uow.profiles.reassign_customer(merged.id, master_customer_id)
                note = "perfil heredado del fusionado"
            elif merged.status.value in ("AUTHORIZED", "SUSPENDED", "BLOCKED"):
                debt = _open_debt(connection, merged_customer_id)
                if debt > 0:
                    note = (f"perfil del fusionado conservado: debe {debt}; su deuda cuenta "
                            "para el superviviente")
                else:
                    merged.close(f"Fusionado en {master_customer_id}")
                    uow.profiles.update(merged)
                    note = "perfil del fusionado cerrado; se conserva el del superviviente"
                # Decisión del responsable 2026-11-20 («se revisa»): los límites no
                # se suman; el superviviente conserva el suyo y queda para revisión.
                if not master.is_terminal():
                    master.flag_for_review()
                    uow.profiles.update(master)
                    uow.audit.record(
                        action=_LIMIT_REVIEW, actor_user_id=actor_user_id,
                        customer_id=master_customer_id, profile_id=master.id,
                        operation_id=operation_id,
                        reason="Fusión de clientes con crédito: revisar el límite",
                        after_json=json.dumps({
                            "survivor_limit": str(master.credit_limit),
                            "merged_limit": str(merged.credit_limit),
                            "merged_customer_id": merged_customer_id}))
                    note += "; límite del superviviente marcado para revisión"
            else:
                note = (f"el fusionado tenía una solicitud de crédito {merged.status.value}; "
                        "se conserva el perfil del superviviente")
            uow.audit.record(
                action=_ACTION, actor_user_id=actor_user_id, customer_id=master_customer_id,
                profile_id=merged.id, operation_id=operation_id,
                reason=f"Fusión de {merged_customer_id} en {master_customer_id}",
                after_json=json.dumps({"merged_customer_id": merged_customer_id,
                                       "note": note, "receivables": moved},
                                      ensure_ascii=False))
        return CustomerCreditResult.ok(note + transferred, entity_id=merged.id,
                                       operation_id=operation_id, receivables=moved)


def _transfer_receivables(connection, merged_id: str, master_id: str, actor_user_id: str,
                          operation_id: str) -> list[dict]:
    if not _table_exists(connection, "receivables"):
        return []
    from datetime import datetime

    from backend.application.use_cases.finance.transfer_customer_receivables_use_case import (
        TransferCustomerReceivablesUseCase,
    )
    from backend.shared.business_dates import resolve_timezone

    return TransferCustomerReceivablesUseCase().execute(
        connection, from_customer_id=merged_id, to_customer_id=master_id,
        transfer_date=datetime.now(resolve_timezone(None)).date(),
        operation_id=operation_id, actor_user_id=actor_user_id,
        reason=f"Fusión de {merged_id} en {master_id}")


def _open_debt(connection, customer_id: str):
    from backend.application.customer_credit.queries.customer_accounts_receivable_summary_query import (
        CustomerAccountsReceivableSummaryQuery,
    )
    return CustomerAccountsReceivableSummaryQuery(connection).get_summary(
        customer_id).current_exposure


def _table_exists(connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
