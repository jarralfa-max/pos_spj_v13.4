# config/numbers.py — Routing por número de WhatsApp
"""
Cada número de WhatsApp tiene un tipo que determina el flujo.

SDLC-WA-013 (decisión del responsable 2026-11-20): el registro vivo es la
tabla canónica `whatsapp_channel_numbers` (número → cuenta → sucursal → rol).
La tabla legacy ya no es fuente. Mientras no exista el alta de números
(SDLC-WA-043) el registro puede quedar vacío: se avisa en el log y en
`/health`, y el webhook sigue respondiendo (un número desconocido se trata como
global, así que se le pregunta la sucursal al cliente).
"""
from __future__ import annotations
from enum import Enum
from typing import Optional, Dict, List
import logging

logger = logging.getLogger("wa.numbers")

#: Estados del número que reciben y envían mensajes.
USABLE_STATUSES = ("ACTIVE", "DEGRADED")


class NumeroTipo(str, Enum):
    VENTAS = "ventas"           # Atención a clientes, pedidos, cotizaciones
    INTERNO = "interno"         # Staff: alertas, RRHH, comunicación interna
    NOTIFICACIONES = "notif"    # Solo salida: notificaciones automáticas
    GLOBAL = "global"           # Todas las sucursales — requiere selección


#: Rol canónico (`ChannelRole`) → tipo de flujo del camino vivo.
_ROLE_TO_TIPO = {
    "GLOBAL_CUSTOMER_SERVICE": NumeroTipo.GLOBAL,
    "BRANCH_SALES": NumeroTipo.VENTAS,
    "BRANCH_ORDERS": NumeroTipo.VENTAS,
    "DELIVERY": NumeroTipo.VENTAS,
    "INTERNAL_OPERATIONS": NumeroTipo.INTERNO,
    "MARKETING": NumeroTipo.NOTIFICACIONES,
}

#: Para un aviso con sucursal, qué rol de esa sucursal lo envía primero.
_BRANCH_SENDER_PREFERENCE = ("BRANCH_SALES", "BRANCH_ORDERS", "DELIVERY")


class NumeroConfig:
    """Configuración de un número de WhatsApp."""

    def __init__(self, phone_number_id: str, tipo: NumeroTipo,
                 sucursal_id: Optional[str] = None,
                 sucursal_nombre: str = "", display_name: str = "",
                 channel_role: str = "", account_id: str = "",
                 secret_reference_id: Optional[str] = None):
        self.phone_number_id = phone_number_id
        self.tipo = tipo
        self.sucursal_id = sucursal_id
        self.sucursal_nombre = sucursal_nombre
        self.display_name = display_name
        self.channel_role = channel_role
        self.account_id = account_id
        self.secret_reference_id = secret_reference_id

    @property
    def es_global(self) -> bool:
        return self.tipo == NumeroTipo.GLOBAL

    @property
    def requiere_sucursal(self) -> bool:
        return self.es_global or self.sucursal_id is None


class NumberRegistry:
    """Registro de números de WhatsApp dados de alta en `whatsapp_channel_numbers`."""

    def __init__(self, db_conn=None):
        self._numbers: Dict[str, NumeroConfig] = {}
        if db_conn is not None:
            self._load_from_db(db_conn)
        if not self._numbers:
            logger.warning(
                "No hay números de WhatsApp dados de alta en whatsapp_channel_numbers "
                "(activos o degradados). El webhook trata todo número como global y "
                "pregunta la sucursal; el envío usa el número de la integración. "
                "El alta de números llega con SDLC-WA-043.")

    @property
    def is_empty(self) -> bool:
        return not self._numbers

    def _load_from_db(self, db):
        """Carga los números usables de la tabla canónica del canal."""
        try:
            tables = {r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "whatsapp_channel_numbers" not in tables:
                logger.error("Falta la tabla whatsapp_channel_numbers: ¿corrió el esquema del canal?")
                return
            has_branches = "sucursales" in tables
            branch_name = "s.nombre" if has_branches else "''"
            branch_join = "LEFT JOIN sucursales s ON s.id = n.branch_id" if has_branches else ""
            placeholders = ",".join("?" for _ in USABLE_STATUSES)
            rows = db.execute(f"""
                SELECT n.phone_number_external_id, n.channel_role, n.branch_id,
                       {branch_name}, n.display_phone_number, n.account_id,
                       a.secret_reference_id
                FROM whatsapp_channel_numbers n
                LEFT JOIN whatsapp_business_accounts a ON a.id = n.account_id
                {branch_join}
                WHERE n.status IN ({placeholders})
            """, USABLE_STATUSES).fetchall()
        except Exception as e:
            logger.error("Error cargando números de WhatsApp de whatsapp_channel_numbers: %s", e)
            return

        for r in rows:
            tipo = _ROLE_TO_TIPO.get(r[1])
            if tipo is None:
                logger.warning("Número %s con rol desconocido %r: se ignora", r[0], r[1])
                continue
            cfg = NumeroConfig(
                phone_number_id=r[0],
                tipo=tipo,
                sucursal_id=r[2] or None,
                sucursal_nombre=r[3] or "",
                display_name=r[4] or "",
                channel_role=r[1],
                account_id=r[5] or "",
                secret_reference_id=r[6] or None,
            )
            self._numbers[cfg.phone_number_id] = cfg
            logger.info("Número WA: %s (%s) → sucursal %s",
                        cfg.phone_number_id, cfg.channel_role, cfg.sucursal_nombre or "global")

    def get(self, phone_number_id: str) -> Optional[NumeroConfig]:
        return self._numbers.get(phone_number_id)

    def get_by_tipo(self, tipo: NumeroTipo) -> List[NumeroConfig]:
        return [n for n in self._numbers.values() if n.tipo == tipo]

    def get_for_sucursal(self, sucursal_id: str) -> Optional[NumeroConfig]:
        """Número que envía los avisos de una sucursal, por rol preferente."""
        if not sucursal_id:
            return None
        candidates = [n for n in self._numbers.values() if n.sucursal_id == sucursal_id]
        for role in _BRANCH_SENDER_PREFERENCE:
            for n in candidates:
                if n.channel_role == role:
                    return n
        return None
