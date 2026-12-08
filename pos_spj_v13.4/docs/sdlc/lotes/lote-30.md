# Lote 30 — Terminales y sincronización (rama `fix/lote-30`)

Base: `sdlc/sdlc-sync-006` @ `e70ae22a`. Corrección directa de intents aprobados
(sin spec/plan). Fecha: 2026-12-08.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ARQ-OFF-002 | LISTO | `7ae5d84f` |
| SDLC-ARQ-SYNC-004 | ESPERA: depende de SDLC-ARQ-TERM-001 (no hecho) | — |
| SDLC-ARQ-TERM-006 | ESPERA: depende de SDLC-ARQ-TERM-001 (no hecho) | — |

## SDLC-ARQ-OFF-002: tokens móviles sin verificar revocaciones — LISTO

El problema seguía: `backend/api/mobile_session.py:35-70` firmaba los permisos
del inicio de sesión con 15 min de vida y `verify()` sólo comprobaba firma y
expiración. La prueba de integración lo confirmó antes del arreglo: tras dar de
baja al usuario y subir la versión de concesiones, `/api/mobile/session/me`
seguía respondiendo 200.

Cambios (mismo patrón que `session_grant_refresh` del escritorio, PER-08):
- `backend/api/mobile_session.py`: nuevo protocolo `GrantRevalidator`
  (`grant_version()`, `revalidate(identity)`). `MobileSessionTokenService`
  acepta `grants=`; el token guarda `gv` (versión leída ANTES de resolver la
  identidad). En cada `verify()` se compara `gv` con la versión vigente de
  `security_grant_versions`; si difiere, la identidad se vuelve a resolver:
  `None` → 401 «Sesión móvil revocada»; si no, permisos recalculados. Si la
  versión o la revalidación no se pueden leer, falla cerrado con 503. Tokens
  sin `gv` (emitidos antes del cambio) se revalidan en cada petición.
- `backend/api/mobile_credentials.py`: `DatabaseMobileCredentialVerifier`
  implementa `grant_version()` (`SqliteGrantVersionRepository`) y
  `revalidate()` (las mismas reglas que el login: usuario activo + permiso
  `LOGISTICA.embarque.ver` vía `AuthorizerPermissionChecker`, permisos con
  `_permissions`), sin pedir la clave otra vez.
- `backend/api/service_host.py`: la composición real pasa el verificador
  también como `grants`. Sin `grants` (dobles de prueba) el servicio se
  comporta como antes.

Pruebas:
- `tests/unit/logistics/test_mobile_session.py`: 4 nuevas (sin cambios no se
  revalida; revocado → 401; permiso retirado desaparece de la sesión; versión
  ilegible → 503). Fallaban las 4 antes del arreglo.
- `tests/integration/logistics/test_mobile_api_host_32cfbf.py::test_revoked_user_loses_the_mobile_session_without_waiting_for_expiry`:
  composición real (`service_host.build_app`), baja del usuario + `bump()` →
  la siguiente petición responde 401. Fallaba (200) antes del arreglo.

Residual no cubierto (fuera de alcance, no verificado): la revalidación
conserva la sucursal/almacén del token; si se reasigna la sucursal del usuario
el token no la cambia hasta expirar. Las rutas que suben la versión son las ya
existentes (roles, permisos de usuario, baja/alta, asignación de roles); un
cambio de `usuarios_sucursales` que no la suba no se detecta.

## Ítems en ESPERA

- SDLC-ARQ-SYNC-004 y SDLC-ARQ-TERM-006: dependen de SDLC-ARQ-TERM-001, que no
  está hecho. No se tocaron.

## Migraciones

Ninguna (la tabla `security_grant_versions` ya existe desde la 347). Rango
asignado 510-514 sin usar.

## Pruebas finales (desde `pos_spj_v13.4/`, `QT_QPA_PLATFORM=offscreen`)

- `python -m compileall -q .` → exit 0.
- `tests/unit/logistics/` → 12 passed.
- `tests/integration/logistics/test_mobile_api_host_32cfbf.py` → 11 passed.
- `tests/integration/logistics/test_mobile_api.py` → 3 passed.
- `tests/integration/logistics/test_driver_pwa_api.py` → 9 passed.
- `tests/integration/test_analytics_api.py` → 6 passed.
- `tests/integration/logistics/test_container_labels_qr_20261017.py` → 16 passed, 2 failed (preexistentes, ver abajo).
- Arquitectura: `test_no_int_id_casts` 2 passed, `test_station_never_talks_to_postgresql` 3 passed,
  `test_permission_codes_contract` 11 passed, `test_security_writes_publish` 7 passed.

## Fallos preexistentes

- `test_container_labels_qr_20261017.py::test_preview_decodes_with_the_same_reader_the_phone_uses`
  y `::test_pwa_loads_without_javascript_errors_in_an_old_browser` («jsQR no
  cargó»): dependen de QtWebEngine en el entorno; ya documentados en
  `docs/sdlc/lotes/integracion-ronda-3.md:127` y `lote-19.md:74`. No tocan la
  sesión móvil.
- Una corrida conjunta de los 6 archivos de la API móvil en un solo proceso
  agotó el tope de 10 min (el equipo es lento con corridas en paralelo); por
  archivo pasan todos salvo los dos anteriores.
