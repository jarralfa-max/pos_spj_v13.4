# Lote 14 — Permisos, sesiones y seguridad (ronda 2)

- **Rama:** `fix/lote-14`, salida de `claude/erp-financial-bounded-context-uqxz6b` (a6ae261a).
- **Fecha:** 2026-11-14/16.
- **Resultado:** 4 ítems LISTO (SEC-002 limitado a Caja, con seguimiento declarado). 2 en ESPERA. Ninguno BLOQUEADO ni DESCARTADO.

## Ítems

| Ítem | Estado | Commits | Prueba que lo cubre |
|---|---|---|---|
| SDLC-ARQ-SESS-001 | LISTO | 7abb6951, d4918bea | `tests/integration/shell/test_session_permissions_follow_grants.py` (7) |
| SDLC-ARQ-SESS-002 | LISTO | 4306d48f, 04399666, cddbae1f | `tests/unit/security/test_session_lock.py` (11), `tests/integration/security/test_session_idle_lock_setting.py` (6), `tests/integration/shell/test_session_lock_shell.py` (9), `tests/unit/test_usuarios_roles_page.py::TestSessionIdleLockCard` (2) |
| SDLC-SEC-001 | LISTO | 40b646f5 | `tests/integration/configuracion/test_user_password_policy.py` (9) |
| SDLC-SEC-002 | LISTO en Caja; los demás módulos quedan como seguimiento | dbf5ece4, d7a70993 | `tests/integration/cash_register/test_cash_authorizer_proof.py` (5) |
| SDLC-ARQ-AUD-002 | ESPERA: depende de SDLC-ARQ-TERM-001, bloqueado parcial | — | — |
| SDLC-ARQ-AUD-003 | ESPERA: depende de SDLC-ARQ-AUD-001, sin integrar | — | — |

Evidencia de rojo antes del arreglo:
- **SESS-001:** 5 de 6 pruebas fallaban; T5 (A → logout → B) ya pasaba y es de caracterización.
- **SEC-001:** las 9 fallaban. La de re-hash de bcrypt fallaba por la importación de `default_password_verifier`, no por comportamiento: es caracterización.
- **SEC-002:** fallaban 4 de 5. La de alcance de sucursal ya pasaba y es de caracterización.
- **SESS-002:** las pruebas se escribieron junto con el código. La única evidencia de rojo es que en HEAD `SessionManager` no tenía `lock`, `unlock` ni `status`: `grep -c` daba 0.

### SDLC-ARQ-SESS-001

- `LegacySessionAdapter.current_context()` devuelve el contexto efectivo, con las concesiones recargadas. Si la cuenta está desactivada, el contexto queda sin permisos y sin roles.
- `DesktopRouter` acepta `context_source` y lo consulta en cada navegación y en cada `current_route_still_allowed()`.
- `SessionGrantFollower` corre antes de cada navegación y cada 3 s como servicio de fondo. Lleva los permisos vigentes al router, al menú y a la barra superior. Si la pantalla abierta quedó revocada, sale de ella. Si la cuenta se desactivó o el usuario ya no tiene ningún módulo, cierra la sesión. Sin cambios, no toca la ventana ni la caché de vistas.
- Un clic en el menú sobre una entrada recién revocada muestra un aviso y no lanza la excepción al manejador global.

### SDLC-ARQ-SESS-002

- `SessionManager` tiene ahora `status`, `lock` y `unlock`. `status` aplica el vencimiento perezoso también a una sesión LOCKED. Se agregan los eventos `USER_SESSION_LOCKED` y `USER_SESSION_UNLOCKED`.
- `SessionLockService` (`backend/application/security/session_lock.py`):
  - bloquea por inactividad;
  - desbloquea sólo con la clave del mismo usuario de la sesión, con el verificador del login, que incluye el bloqueo por intentos;
  - aplica el TTL absoluto de 8 h.
- Shell:
  - `SessionLockController` se registra como servicio de fondo en el supervisor. Registra la actividad de teclado, clic, rueda y toque, como mucho cada 30 s, y revisa la sesión cada 15 s.
  - `SessionLockDialog` muestra el logo completo y ofrece dos salidas: contraseña o cerrar sesión. Esc, la X y `reject()` no lo cierran.
  - «Bloquear sesión» (`Icons.LOCK`) está en Archivo y en el menú de usuario.
  - Al vencer la sesión se avisa y se vuelve al login. La caja y el turno no se tocan.
- Configuración → Usuarios y Roles → tarjeta «Sesión»: minutos de inactividad, 30 por omisión, en el parámetro gobernado `security.session.idle_lock_minutes`. Se edita con `CONFIGURACION.sesion.editar`, que se comprueba en `SaveSessionLockSettingsUseCase`.
- No se usa `TopBar.set_session_state('locked'/'expiring')`: esa parte es de SDLC-UI-013.

### SDLC-SEC-001

- `SaveUserCommand` lleva `password` en claro y ya no lleva `password_hash`. `SaveUserUseCase` aplica `PasswordPolicy` y hashea con `primary_password_hasher()` (Argon2id). Una edición sin contraseña conserva el hash.
- El presenter de Configuración ya no importa ni usa bcrypt.
- El alta del dueño (`ProvisionInstallationUseCase`) y la recuperación usan `primary_password_hasher()`. El login y el verificador de autorizador usan `default_password_verifier()`. Los hashes bcrypt existentes siguen validando y se re-hashean a Argon2id al iniciar sesión; ese comportamiento ya existía y se cubre con una prueba.
- `argon2-cffi` ya estaba en `requirements.txt` y en `installer/windows/requirements-release.txt`.

### SDLC-SEC-002

- `AuthorizerProofRegistry` (`backend/application/security/authorizer_proof.py`): `verify_authorizer` de Caja emite una prueba por cada usuario verificado con su clave. Los comandos de Caja que reciben `authorized_by` la canjean una sola vez y la prueba vence a los 120 s: movimiento manual, retiro a bóveda y reverso. Un id tecleado sin clave ya no autoriza.
- `AuthorizerPermissionChecker`, el verificador compartido, niega a los usuarios inactivos mediante `SqlitePermissionRepository.user_is_active`. Una tabla `usuarios` reducida, sin columna `activo`, se trata como sin bajas.
- Alcance de sucursal del autorizador: la resolución de permisos por sucursal ya lo impone, porque el rol de un autorizador de otra sucursal no vale en ésta. Queda fijado con una prueba de caracterización.
- No cubierto: las devoluciones con reembolso nacen en POS (`_cash_refund_service` de `sales_pos/composition.py`), cuyo `verify_authorizer` sigue entregando el id sin canje de prueba. Va en el seguimiento de abajo.

## Migraciones

- **407** `407_session_idle_lock` (SESS-002). Sincroniza el catálogo de parámetros gobernados, de donde nace `security.session.idle_lock_minutes`, y siembra `CONFIGURACION.sesion.editar` a `system_owner` y `admin`.
  - Registrada en `migrations/engine.py` y en `MIGRATION_LOG.md`.
  - Probada sólo sobre bases temporales `make_db()` en memoria: idempotente y sólo agrega.
  - `tests/integration/configuracion/test_settings_services.py` corre `migrations.engine.up` completo sobre un archivo temporal (fixture `migrated_db`), 407 incluida, y pasa.
- No hubo carril PostgreSQL.

## Pruebas finales

- `python -m compileall -q .`: sin errores.
- `tests/architecture` completo: **935 passed, 1 skipped, 23 xfailed, 1 xpassed, 0 failed** en 45 min.
  - El XPASS es `test_whatsapp_runtime_imports.py`, que está en la lista (SDLC-WA-016).
  - La corrida empezó antes de d7a70993. Después se repitieron las guardias que leen seguridad, Caja, Configuración y migraciones (`test_cash_ledger_ui_wiring`, `test_configuracion_use_cases_are_authorized`, `test_erp_chain_wiring_ratchet`, `test_no_int_id_casts`, `test_standalone_migrations_registered`): 20 passed.
- Áreas tocadas: `tests/unit/security`, `tests/integration/security`, `tests/integration/configuracion`, `tests/unit/configuracion`, `tests/unit/test_usuarios_roles_page.py`, `tests/integration/shell`, `tests/unit/shell`, `tests/ui/shell` y `tests/integration/cash_register`. Resultado: **1738 passed**, 0 failed.
- Usuarios de `AuthorizerPermissionChecker` y de verificación de autorizador: 57 archivos de POS, Precios, Cárnico, Fidelidad, Pedidos, etc., corridos por archivo. Todos pasan salvo los preexistentes listados abajo.
- Después: `tests/ui/test_login_window.py`, `test_session_lock_shell.py` y `test_usuarios_roles_page.py` (27 passed).
- No verificado: vencimiento del TTL o cierre forzado mientras otro diálogo modal (`exec_()`, por ejemplo el cobro) está abierto. Se probó sólo el bloqueo con la ventana sola.

## Fallos preexistentes (no causados por este lote)

- `tests/integration/pricing/test_pricing_write_layer.py` (3) y `tests/integration/test_pricing_channels_validity_minimum.py` (3) dan `no such column: sucursal_id`: el fixture tiene una tabla `usuarios` sin `sucursal_id`. Fallan igual restaurando las versiones base (a6ae261a) de `authorizer_permission_checker.py` y `permission_repository.py`. Es el mismo patrón que SDLC-CORE-011 y no están en `known_failures.txt`.
- `tests/ui/test_operations_standard_dialogs.py::test_payment_enter_adds_local_line_and_cancel_never_starts_checkout` falla con `StopIteration`: no encuentra el botón «Cancelar» de `PaymentDialog`. Sin `-x`, el archivo no termina.
  - Usa presenters falsos de POS e Inventario y no importa ningún archivo del diff de este lote.
  - **No verificado en base.**

## Decisiones a confirmar (respondidas el 2026-11-20, ver abajo)

- SESS-001: si la cuenta se desactiva o el usuario se queda sin ningún módulo con la sesión abierta, el shell avisa y cierra la sesión automáticamente. El intent no lo fija.
- SESS-002:
  - El TTL de 8 h es absoluto: la actividad no lo alarga.
  - Al vencer se vuelve al login y se pierde lo que no se guardó en pantalla, igual que con un cierre manual. La caja y el turno quedan abiertos.
- SESS-002: hay un solo valor, 30 min, para POS y terminal administrativa. El parámetro admite ámbito WORKSTATION, pero la tarjeta sólo edita el global. El rango aceptado es de 1 a 480 min.
- SESS-002: los intentos fallidos al desbloquear cuentan para el bloqueo de cuenta por intentos, porque se usa el mismo verificador del login.
- SESS-002: `CONFIGURACION.sesion.editar` sólo se siembra a system_owner y admin.
- SESS-002 (valores técnicos que eligió el corrector): la sesión se revisa cada 15 s y la actividad se registra como mucho cada 30 s.
- SEC-001: se usa `PasswordPolicy` tal cual: 12 o más caracteres, mayúscula, minúscula, número y símbolo. Las contraseñas existentes no se revalidan; sólo las nuevas o las que se cambian.
- SEC-002: la prueba de clave del autorizador vale para una operación y vence a los 120 s. El intent no fija la vigencia.
- SEC-002: `SessionOrAuthorizerBranchScopeChecker` sigue devolviendo verdadero para el autorizador. Hoy el alcance lo da la resolución de permisos por sucursal. Si se quiere una regla explícita, por ejemplo la de `CashSessionBranchScopeChecker` aplicada al autorizador, hay que decidirla.
- SEC-002, seguimiento fuera de alcance: POS (`sales_pos`, incluidas las devoluciones con reembolso a Caja), Cárnico, Fidelidad y Transferencias siguen pasando el id del autorizador desde la pantalla, sin canje de prueba en backend. La regla de usuario inactivo sí les aplica, porque vive en `AuthorizerPermissionChecker`.

## Decisiones del responsable 2026-11-20

| # | Pregunta | Respuesta (Alfred) | Qué se hizo | Commit | Prueba |
|---|---|---|---|---|---|
| 1 | ¿Cerrar la sesión cuando la cuenta se desactiva o el usuario se queda sin módulos? | Sí | Ya lo hacía `SessionGrantFollower` (7abb6951): avisa con un mensaje claro y emite `logout_requested`, que vuelve al login, una sola vez. Se fijan con prueba el caso sin módulos y el texto del mensaje. Sin código nuevo. | 774bea98 | `test_session_permissions_follow_grants.py::test_losing_every_module_closes_the_session_with_a_clear_message`, `::test_a_deactivated_account_is_told_why_the_session_closes` |
| 2 | ¿TTL de 8 h absoluto, volviendo al login con caja y turno abiertos? | Sí, pero no se borran datos | Sin código nuevo: al vencer, `_logout_and_reauthenticate` revoca la sesión y suelta la ventana sin escribir en la base. La prueba recorre el camino real y comprueba que el turno sigue `OPEN` sin `closed_at`, que la venta y sus líneas siguen en la base, y que al volver a entrar el cajero recupera su turno (`ActiveShiftResolver`) y su venta (`open_sale(recover=True)`, auditoría V03). | a04c837c | `tests/integration/shell/test_session_expiry_keeps_data.py` |
| 3 | ¿30 min únicos (1–480) para POS y terminal administrativa? | Sí | Sólo se registra la decisión. | — | — |
| 4 | ¿Los intentos fallidos al desbloquear cuentan para el bloqueo de cuenta? | Sí | Ya contaban, porque se usa el mismo verificador del login. Se fija con prueba: tras el límite de intentos ni la clave correcta desbloquea y la cuenta queda bloqueada. | 30bce058 | `test_session_lock_shell.py::test_failed_unlocks_count_for_the_account_lockout` |
| 5 | ¿Vigencia de 120 s para la prueba de clave del autorizador? | Sí | Sólo se registra la decisión. | — | — |
| 6 | ¿Regla explícita de alcance por sucursal para el autorizador? | Sí | `AuthorizerBranchScopeChecker` exige que el autorizador esté activo y que uno de sus roles valga en la sucursal de la operación: sucursal propia, asignada, rol con ámbito o acceso total (`AccessScopeResolver.covers`). Se cablea en Caja y en el reembolso a Caja desde el POS. Antes, una excepción por usuario, que vale en cualquier sucursal, bastaba para autorizar fuera de su sucursal. La prueba falló antes del arreglo. | 106794f5 | `test_cash_authorizer_proof.py::test_an_authorizer_of_another_branch_is_rejected_even_with_a_user_grant`, `::test_an_authorizer_assigned_to_the_branch_is_accepted` |

- Sin migraciones nuevas: el rango 408–410 queda libre.
- Suites corridas tras los cambios, en primer plano:
  - `tests/integration/cash_register`, `tests/e2e/test_cash_sale_refund_flow.py`, `tests/e2e/test_cash26_shift_e2e.py` y `tests/unit/security`: 443 passed.
  - Devoluciones de POS (`test_sales_partial_return_effects.py`, `test_sales_returns.py`, `test_sales_pos_screen_flows.py`): 50 passed.
  - `tests/integration/shell/test_session_permissions_follow_grants.py` (9), `test_session_lock_shell.py` y `test_session_expiry_keeps_data.py` (11), y `tests/unit/shell` con la guardia de migraciones (282): todo pasa.
  - Las pruebas de las decisiones 1, 2 y 4 son de caracterización: ya pasaban antes, porque el comportamiento existía. Sólo la de la decisión 6 falló antes del arreglo.
- Pendiente igual que antes: los demás módulos (POS fuera del reembolso, Cárnico, Fidelidad, Transferencias) no tienen todavía `authorizer_scopes` ni canje de prueba de clave.
