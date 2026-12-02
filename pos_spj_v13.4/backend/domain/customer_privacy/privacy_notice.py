"""Aviso de privacidad simplificado del canal WhatsApp (SDLC-WA-034).

Decisión del responsable (2026-12-01): por WhatsApp nunca se manda el aviso
completo; se muestra un aviso simplificado corto con enlace al integral, versión
`AP-WA-v1` con fecha de vigencia, que se acepta con el botón «Acepto». La versión
aceptada queda en el consentimiento `PRIVACY_NOTICE` del cliente.

La razón social y el enlace al aviso integral NO viven aquí: son datos de la
empresa (Configuración → Empresa) y se inyectan al presentar el aviso. Sin
ellos el aviso no se puede mostrar y el registro no procede.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class PrivacyNoticeNotConfiguredError(ValueError):
    """Falta la razón social o el enlace al aviso integral en la empresa."""


@dataclass(frozen=True)
class PrivacyNoticeVersion:
    code: str
    effective_from: date
    template: str

    def render(self, *, legal_name: str, full_notice_url: str) -> str:
        razon = (legal_name or "").strip()
        enlace = (full_notice_url or "").strip()
        faltan = [n for n, v in (("razón social", razon), ("enlace al aviso integral", enlace))
                  if not v]
        if faltan:
            raise PrivacyNoticeNotConfiguredError(
                "Configure en Empresa: " + " y ".join(faltan))
        return self.template.format(razon_social=razon, enlace=enlace)

    def evidence(self, *, channel_reference: str = "") -> str:
        """Texto de evidencia del consentimiento: versión, vigencia y referencia."""
        base = f"{self.code}|vigente desde {self.effective_from.isoformat()}"
        return f"{base}|{channel_reference}" if channel_reference else base


#: Texto aprobado (borrador del 2026-12-01) con los datos de la empresa por inyectar.
WHATSAPP_PRIVACY_NOTICE = PrivacyNoticeVersion(
    code="AP-WA-v1",
    effective_from=date(2026, 12, 1),
    template=(
        "{razon_social} usará tu nombre, teléfono y dirección para registrar y entregar "
        "tus pedidos, cobrarlos y avisarte de su estado. Con tu permiso, también para "
        "enviarte promociones. Consulta el aviso de privacidad integral en {enlace}. "
        "¿Aceptas?"
    ),
)

__all__ = ["PrivacyNoticeNotConfiguredError", "PrivacyNoticeVersion", "WHATSAPP_PRIVACY_NOTICE"]
