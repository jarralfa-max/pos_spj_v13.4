"""Payment provider verification service — keeps HTTP out of PyQt (FASE 8).

SDLC-PAY-022: antes se probaba con ``GET /v1/payment_methods``, que responde
con cualquier token válido de CUALQUIER cuenta, así que «éxito» no decía nada
de la cuenta cobradora. Ahora la prueba consulta la cuenta dueña del token
(``GET /users/me`` con el SDK oficial, decisión del responsable para
SDLC-PAY-009) y sólo dice «conectado» si:

- la cuenta responde con su identificador;
- coincide con la cuenta esperada, cuando la instancia la declara
  (``config["account_id"]``);
- el token corresponde al ambiente de la instancia (un token ``TEST-`` nunca
  pasa en PRODUCCIÓN).

El alcance de Point (terminales) NO se verifica aquí: depende de la API de
terminales que llega con SDLC-PAY-012; el mensaje lo dice.

El token nunca aparece en el mensaje ni en los registros.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from backend.application.dto.diagnostics import DiagnosticResult

logger = logging.getLogger("spj.payments.verification")

_PRODUCTION = "PRODUCTION"


def _default_sdk(token: str):
    import mercadopago  # SDK oficial (installer/windows/requirements-release.txt)

    return mercadopago.SDK(token)


class PaymentProviderVerificationService:
    """Verifies a Mercado Pago access token; the UI only renders the result."""

    def __init__(self, sdk_factory: Callable[[str], Any] | None = None) -> None:
        self._sdk_factory = sdk_factory or _default_sdk

    def verify_mercado_pago_token(self, token: str, *, environment: str = _PRODUCTION,
                                  expected_account_id: str | None = None) -> DiagnosticResult:
        token = (token or "").strip()
        if not token:
            return DiagnosticResult.failure("Ingresa el Access Token primero.")
        environment = str(environment or _PRODUCTION).strip().upper()
        if environment == _PRODUCTION and token.upper().startswith("TEST-"):
            return DiagnosticResult.failure(
                "El token es de pruebas (TEST-) y la instancia es de producción.")
        try:
            answer = self._sdk_factory(token).user().get()
        except Exception as exc:  # noqa: BLE001 - red caída, SDK ausente: falla explícita
            logger.warning("Prueba de Mercado Pago sin respuesta: %s", type(exc).__name__)
            return DiagnosticResult.failure(
                f"Sin conexión con Mercado Pago ({type(exc).__name__}).")
        status = (answer or {}).get("status")
        body = (answer or {}).get("response") or {}
        if status != 200 or not isinstance(body, dict) or not body.get("id"):
            return DiagnosticResult.failure(
                f"Mercado Pago rechazó el token (HTTP {status}).")
        account_id = str(body.get("id"))
        if expected_account_id and str(expected_account_id).strip() != account_id:
            return DiagnosticResult.failure(
                f"El token es de la cuenta {account_id}, no de la cuenta configurada "
                f"{str(expected_account_id).strip()}.")
        return DiagnosticResult.success(
            f"Conectado a la cuenta {account_id} ({environment}). "
            "Alcance de Point no verificado (SDLC-PAY-012).",
            account_id=account_id, environment=environment)
