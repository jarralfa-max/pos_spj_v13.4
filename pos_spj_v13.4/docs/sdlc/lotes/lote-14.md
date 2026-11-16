# Lote 14 — Permisos, sesiones y seguridad (ronda 2)

- **Rama:** `fix/lote-14`, salida de `claude/erp-financial-bounded-context-uqxz6b` (a6ae261a).
- **Fecha:** 2026-11-14/16.
- **Estado:** en curso (este archivo se actualiza en el commit de cada ítem).

## Ítems

| Ítem | Estado | Commit | Prueba que lo cubre |
|---|---|---|---|
| SDLC-ARQ-SESS-001 | LISTO | 7abb6951, d4918bea | `tests/integration/shell/test_session_permissions_follow_grants.py` (7) |
| SDLC-ARQ-SESS-002 | LISTO | 4306d48f + siguiente | `tests/unit/security/test_session_lock.py` (11), `tests/integration/security/test_session_idle_lock_setting.py` (6), `tests/integration/shell/test_session_lock_shell.py` (9), `tests/unit/test_usuarios_roles_page.py::TestSessionIdleLockCard` (2) |
| SDLC-SEC-001 | LISTO | 40b646f5 | `tests/integration/configuracion/test_user_password_policy.py` (9) |
| SDLC-SEC-002 | LISTO (Caja); otros módulos con el mismo patrón quedan como seguimiento | (este commit) | `tests/integration/cash_register/test_cash_authorizer_proof.py` (5) |
| SDLC-ARQ-AUD-002 | ESPERA: depende de SDLC-ARQ-TERM-001 (bloqueado parcial) | — | — |
| SDLC-ARQ-AUD-003 | ESPERA: depende de SDLC-ARQ-AUD-001 (sin integrar) | — | — |

## Migraciones

- 407 `407_session_idle_lock` (SESS-002): parámetro `security.session.idle_lock_minutes` + permiso `CONFIGURACION.sesion.editar` a system_owner/admin.

## Decisiones a confirmar
- SEC-002: la prueba de clave del autorizador vale para UNA operación y vence a los 120 s (el intent no fija la vigencia).
- SEC-002: el alcance de sucursal del autorizador lo impone la resolución de permisos por sucursal (`PermissionQueryService`); `SessionOrAuthorizerBranchScopeChecker` sigue devolviendo verdadero para él. Se fijó con prueba de caracterización; si se quiere una regla explícita (p. ej. la de `CashSessionBranchScopeChecker` aplicada al autorizador), hay que decidirla.
- SEC-002 (seguimiento, fuera de alcance): POS (`sales_pos`), Cárnico, Fidelidad y Transferencias siguen pasando el id del autorizador desde la pantalla; la regla de usuario inactivo sí les aplica porque está en `AuthorizerPermissionChecker`.
- SEC-001: se usa `PasswordPolicy` tal cual (12+ caracteres, mayúscula, minúscula, número y símbolo). Contraseñas de usuarios ya existentes no se revalidan; sólo las nuevas o cambiadas.

- SESS-001: si la cuenta se desactiva o el usuario se queda sin ningún módulo con la sesión abierta, el shell avisa y **cierra la sesión** automáticamente (el intent no lo fija).
- SESS-002: el TTL de 8 h es **absoluto** (la actividad no lo alarga); al vencer se vuelve al login y se pierde lo no guardado en pantalla, igual que un cierre manual. Caja y turno quedan abiertos.
- SESS-002: un solo valor (30 min) para POS y terminal administrativa; se permite sobrescribir por estación (ámbito WORKSTATION). Rango aceptado 1–480 min.
- SESS-002: los intentos fallidos al desbloquear **cuentan** para el bloqueo de cuenta por intentos (mismo verificador del login).
- SESS-002: el permiso `CONFIGURACION.sesion.editar` sólo se siembra a system_owner/admin.
