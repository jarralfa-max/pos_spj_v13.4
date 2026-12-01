"""Adaptador de la página «Pendientes» de Mermas (SDLC-LOSS-001).

Sin SQL ni reglas: todo lo decide ``LossApprovalService``. Cada clic de
Aprobar/Rechazar arma un comando con su propio ``operation_id``.
"""

from __future__ import annotations

from backend.application.losses.approval import ApproveLossCommand
from backend.shared.ids import new_uuid

_ESTADOS = {"SUBMITTED": "Enviada", "UNDER_REVIEW": "En revisión"}


class LossApprovalPresenter:
    def __init__(self, service, context_provider) -> None:
        self._service = service
        self._context_provider = context_provider

    def pending(self) -> list[dict]:
        return self._service.pending(self._context_provider())

    @staticmethod
    def rows(cases) -> tuple[list[list[str]], list[str]]:
        filas = [[str(c["occurred_at"] or "")[:16].replace("T", " "),
                  _ESTADOS.get(c["status"], c["status"]), str(c["classification"] or ""),
                  str(c["reason"] or ""), str(c["lines"] or ""), str(c["notes"] or "")]
                 for c in cases]
        return filas, [str(c["id"]) for c in cases]

    def approve(self, case_id: str, reason: str):
        return self._service.approve(ApproveLossCommand(
            new_uuid(), case_id, self._context_provider(), reason))

    def reject(self, case_id: str, reason: str):
        return self._service.reject(ApproveLossCommand(
            new_uuid(), case_id, self._context_provider(), reason))
