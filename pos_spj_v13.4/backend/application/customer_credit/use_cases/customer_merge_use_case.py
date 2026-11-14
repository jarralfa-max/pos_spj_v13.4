"""SDLC-CRM-001 — qué pasa con el crédito cuando un cliente se fusiona en otro.

Antes la fusión de Clientes escribía ``customer_credit_profiles`` directo y
cerraba el perfil AUTHORIZED del fusionado sin mirar su saldo. Ahora Clientes
llama a este caso de uso (su puerto hacia Crédito) dentro de la misma
transacción de la fusión:

* el superviviente no tiene perfil → hereda el del fusionado;
* ambos tienen y el fusionado NO debe nada → el del fusionado se cierra;
* ambos tienen y el fusionado SÍ debe → su perfil NO se cierra. Su deuda
  (documentos de Finanzas, que no se reescriben — auditoría CRM F06) ya cuenta
  para la exposición del superviviente por ``CustomerIdentityResolver``.

No mueve dinero ni documentos contables: no hay asiento que registrar.
Deja rastro en ``customer_credit_audit_log``.
"""

from __future__ import annotations

import json

from backend.application.customer_credit.result import CustomerCreditResult
from backend.infrastructure.db.repositories.customer_credit.unit_of_work import (
    CustomerCreditUnitOfWork,
)

_ACTION = "CUSTOMER_CREDIT_MERGED"


class ConsolidateCreditOnCustomerMergeUseCase:
    """Sin permiso propio: lo invoca la fusión, que ya exigió la autorización
    en caliente de ``CLIENTES.duplicados.fusionar``."""

    def execute(self, connection, *, merged_customer_id: str, master_customer_id: str,
                actor_user_id: str, operation_id: str) -> CustomerCreditResult:
        if not _table_exists(connection, "customer_credit_profiles"):
            return CustomerCreditResult.ok("sin crédito", operation_id=operation_id)
        with CustomerCreditUnitOfWork(connection) as uow:
            merged = uow.profiles.get_by_customer_id(merged_customer_id)
            if merged is None:
                return CustomerCreditResult.ok("sin crédito", operation_id=operation_id)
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
            else:
                note = (f"el fusionado tenía una solicitud de crédito {merged.status.value}; "
                        "se conserva el perfil del superviviente")
            uow.audit.record(
                action=_ACTION, actor_user_id=actor_user_id, customer_id=master_customer_id,
                profile_id=merged.id, operation_id=operation_id,
                reason=f"Fusión de {merged_customer_id} en {master_customer_id}",
                after_json=json.dumps({"merged_customer_id": merged_customer_id,
                                       "note": note}, ensure_ascii=False))
        return CustomerCreditResult.ok(note, entity_id=merged.id, operation_id=operation_id)


def _open_debt(connection, customer_id: str):
    from backend.application.customer_credit.queries.customer_accounts_receivable_summary_query import (
        CustomerAccountsReceivableSummaryQuery,
    )
    return CustomerAccountsReceivableSummaryQuery(connection).get_summary(
        customer_id).current_exposure


def _table_exists(connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
