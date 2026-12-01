"""NotificationInboxFeed — CRM-43.

Conecta la campana de la barra superior (`NotificationDrawer`, que desde SHELL-11
esperaba una fuente) con la bandeja personal de avisos del ERP
(`UserInboxService` sobre `notification_inbox`): recordatorios del CRM, avisos de
automatizaciones, alertas de productos y de entregas.

Sólo presenta: lee los avisos del usuario de la sesión y, al abrir uno, pide
marcarlo como leído y, si el aviso trae una referencia conocida en `datos`
(SDLC-ORD-008), navega al registro exacto. No hay SQL aquí.
"""
from __future__ import annotations

import logging
from datetime import datetime

from frontend.desktop.shell.application_shell.notification_drawer import (
    NotificationDrawer,
    NotificationItem,
)
from frontend.desktop.shell.application_shell.notification_targets import (
    NotificationTarget,
    resolve_notification_target,
)

logger = logging.getLogger("spj.shell.notifications")


def _parse(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return datetime.now().astimezone()
    return parsed.astimezone() if parsed.tzinfo else parsed


class NotificationInboxFeed:
    def __init__(self, inbox_service, user_id: str) -> None:
        self._inbox = inbox_service
        self._user_id = user_id
        self._drawer: NotificationDrawer | None = None
        self._navigate = None
        self._targets: dict[str, NotificationTarget] = {}

    def attach(self, drawer: NotificationDrawer, *, navigate=None) -> None:
        """`navigate(route_id)` es `ApplicationWindow.navigate`; sin él, abrir un
        aviso sólo lo marca leído."""
        self._drawer = drawer
        self._navigate = navigate
        drawer.notification_activated.connect(self.activate)
        drawer.center_requested.connect(self.open_center)

    def activate(self, notification_id: str) -> bool:
        """Marca leído y, si hay destino, abre el registro. `True` si lo abrió."""
        self.mark_read(notification_id)
        target = self._targets.get(notification_id)
        if target is None or self._navigate is None:
            return False
        try:
            result = self._navigate(target.route_id)
        except Exception:  # noqa: BLE001 - sin permiso o módulo caído: el aviso ya quedó leído
            logger.info("No se pudo abrir %s desde el aviso %s", target.route_id,
                        notification_id, exc_info=True)
            return False
        opener = getattr(getattr(result, "view", None), "open_record", None)
        return bool(callable(opener) and opener(target.page_id, target.record_id))

    def open_center(self) -> None:
        if self._drawer is None:
            return
        from frontend.desktop.shell.application_shell.notification_center_dialog import (
            NotificationCenterDialog,
        )
        dialog = NotificationCenterDialog(self._inbox, self._user_id,
                                          parent=self._drawer.window())
        dialog.exec_()
        self.refresh()

    def refresh(self) -> None:
        if self._drawer is None:
            return
        rows = self._inbox.recent(self._user_id)
        self._targets = {
            row.id: target for row in rows
            if (target := resolve_notification_target(row.kind, row.data)) is not None}
        self._drawer.replace_all(tuple(
            NotificationItem(notification_id=row.id, title=row.title, message=row.body,
                             created_at=_parse(row.created_at), read=row.read)
            for row in rows))

    def mark_read(self, notification_id: str) -> None:
        self._inbox.mark_read(self._user_id, notification_id)
