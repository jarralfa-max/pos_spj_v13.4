"""Prueba de autorizador verificada en backend (SDLC-SEC-002).

Antes `authorized_by` era la cadena que mandaba la pantalla: el backend no la
ataba a la verificación de la clave, así que teclear el id de un gerente
bastaba para autorizar un retiro.

Ahora el manejador que verifica la clave (`VerifyAuthorizerCredentialsUseCase`)
registra aquí una prueba para ese usuario, y el comando que recibe
`authorized_by` la canjea: sin prueba vigente no hay autorización. Cada prueba
sirve para UNA operación y vence a los `DEFAULT_TTL_SECONDS`. Vive en memoria
del proceso (la composición de la pantalla), igual que la sesión.
"""

from __future__ import annotations

import time

#: Vigencia de una prueba entre teclear la clave y ejecutar la operación.
DEFAULT_TTL_SECONDS = 120.0


class AuthorizerProofRegistry:
    def __init__(self, *, ttl_seconds: float = DEFAULT_TTL_SECONDS,
                 clock=time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._issued: dict[str, list[float]] = {}

    def issue(self, user_id: str) -> str:
        user_id = str(user_id or "").strip()
        if user_id:
            self._issued.setdefault(user_id, []).append(self._clock())
        return user_id

    def redeem(self, user_id: str | None) -> bool:
        """Consume una prueba vigente para `user_id`; `False` si no la hay."""
        user_id = str(user_id or "").strip()
        if not user_id:
            return False
        now = self._clock()
        vigentes = [t for t in self._issued.get(user_id, ()) if now - t < self._ttl]
        if not vigentes:
            self._issued.pop(user_id, None)
            return False
        vigentes.pop(0)
        self._issued[user_id] = vigentes
        return True


__all__ = ["AuthorizerProofRegistry", "DEFAULT_TTL_SECONDS"]
