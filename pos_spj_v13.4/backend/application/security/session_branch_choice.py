"""Selector «Sucursal» del inicio de sesión (SDLC-ARQ-SCOPE-001, fase C).

Decide, para un usuario ya autenticado en ESTA estación, si se le muestra el
selector, con qué opciones y con qué valor inicial (regla pura en
``backend.domain.organization.branchless_session``). Las preguntas al resto del
sistema llegan como puertos (callables) que compone el bootstrap: aquí no hay
SQL ni Qt.
"""
from __future__ import annotations

from typing import Callable, Iterable

from backend.domain.organization.branchless_session import (
    HIDDEN_CHOICE,
    SessionBranchChoice,
    branchless_session_allowed,
    is_transversal,
    session_branch_choice,
)


class SessionBranchChoiceQuery:
    def __init__(
        self, *,
        station_type: Callable[[], str],
        anchor_branch_id: Callable[[], str],
        user_reach: Callable[[str], object] | None,
        all_active_branch_ids: Callable[[], Iterable[str]],
        branch_names: Callable[[tuple[str, ...]], Iterable[tuple[str, str]]],
    ) -> None:
        self._station_type = station_type
        self._anchor = anchor_branch_id
        self._reach = user_reach
        self._all_active = all_active_branch_ids
        self._names = branch_names

    def for_user(self, user_id: str) -> SessionBranchChoice:
        # Sin ámbitos de rol (base antigua) no hay alcance transversal que medir.
        if self._reach is None or not user_id:
            return HIDDEN_CHOICE
        tipo = self._station_type()
        alcance = self._reach(user_id)
        company_wide = bool(getattr(alcance, "company_wide", False))
        sitios = frozenset(getattr(alcance, "site_ids", ()) or ())
        transversal = is_transversal(company_wide=company_wide, site_ids=sitios)
        if not branchless_session_allowed(tipo, transversal=transversal):
            return HIDDEN_CHOICE      # no se consultan sucursales que no se mostrarán
        ids = tuple(self._all_active()) if company_wide else tuple(sorted(sitios))
        return session_branch_choice(
            workstation_type=tipo, transversal=transversal,
            branches=self._names(ids) if ids else (), anchor_branch_id=self._anchor())


__all__ = ["SessionBranchChoiceQuery"]
