# Lote 32 — Permisos, sesiones y seguridad (ronda 4)

- **Rama:** `fix/lote-32`, desde `sdlc/sdlc-sync-006` (`e70ae22a`).
- **Fecha:** 2026-12-08.
- **Ítem:** `SDLC-SEC-005` (P3, T0), intent aprobado el 2026-11-05. No tiene `spec.md`; el BACKLOG no tiene decisiones aprobadas que lo mencionen. Se trabajó con el «Objetivo» del intent.
- **Estado del ítem:** LISTO. Partes 1 y 2 corregidas; parte 3 DESCARTADA porque ya estaba resuelta, y queda fijada con una prueba de regresión.

## Partes

| Parte | Estado | Commit | Prueba |
|---|---|---|---|
| 1. Rate limit por cabecera no autenticada | LISTO | `13484e7c` | `tests/integration/central_sync/test_sec005_rate_limit_after_auth.py` (4) |
| 2. Nonce por proceso | LISTO | `4ea8da26` | `tests/unit/central_sync/test_sec005_shared_nonce.py` (3); `tests/integration/central_pg/test_device_nonces_pg.py` (2, sólo CI) |
| 3. Respaldo de secretos en claro | DESCARTADO | `9a510e92` (sólo prueba) | `tests/unit/security/test_sec005_secret_fallback_never_clear.py` (2) |

### 1. Rate limit tras autenticar — LISTO

**Problema (verificado):** en `backend/api/routers/sync.py:76-79` (en la base) la clave del limitador era `X-SPJ-Station-Id`, una cabecera que nadie había autenticado todavía. Con eso un tercero podía hacer dos cosas: agotar la cuota de una estación ajena escribiendo el id de esa estación, o esquivar el tope cambiando el id en cada solicitud.

**Cambio:**
- `CentralSyncWorkflow.handle(..., admit=None)` (`backend/api/central_app.py`) llama a `admit(estacion["id"])` con la estación ya autenticada, por secreto o por firma, y antes de ingerir. Si `admit` lanza, no se ingiere nada.
- El router cobra el tope por minuto a la estación autenticada. Cuando se agota responde 429 con `Retry-After`.
- Las credenciales inválidas (`StationAuthenticationError`) se cuentan por dirección de origen en `sync_auth_failure_limiter`, que usa el mismo tope. Si una dirección agota ese tope, recibe 429 antes de leer el cuerpo.
- `StationRateLimiter` tiene ahora `exhausted()` (consulta sin cobrar) y `record()`.

**Reproducción:** dos pruebas fallaban antes del arreglo: la cuota de una estación ajena se agotaba, y el id rotado nunca recibía 429. Otras dos pruebas son guardas que ya pasaban antes: el tope de la estación autenticada sin ingerir de más, y una estación topada no bloquea a otra que sale por la misma dirección.

### 2. Nonce compartido — LISTO

**Problema (verificado):** `backend/api/central_app.py:43,119,201` usaba `NonceCache()` en memoria (`backend/shared/security/device_signature.py:114-134`). Con dos réplicas de la API, o después de un reinicio, la misma solicitud firmada se volvía a aceptar dentro de la ventana de 300 s. El propio motor del carril `pg` ya contempla «dos réplicas de la API» (`engine.py`, comentario de `PG_MIGRATIONS`). Nota: hoy `deploy/central/spj-central.service` levanta un solo proceso (no usa `--workers`), así que en producción el riesgo vivo era la repetición tras un reinicio.

**Cambio:**
- Migración **p009** (carril `pg`): `central_device_nonces (nonce_key TEXT PK, seen_at TIMESTAMPTZ)` más un índice. Quedó registrada en `PG_MIGRATIONS` y en `migrations/MIGRATION_LOG.md`, y tiene reversa `p009_down`.
- `backend/infrastructure/central/nonce_store.py` → `PostgresNonceStore.add(key, now)`: hace `INSERT ... ON CONFLICT DO NOTHING` en su propia conexión, que se confirma en el acto, así que el nonce queda consumido aunque la solicitud termine en reversa. También purga lo que ya salió de la ventana (TTL de 600 s). Si la base falla, la excepción sube y la solicitud no se acepta.
- `_from_environment` comparte un `PostgresNonceStore` entre el flujo de sync y el de equipos. `NonceCache` en memoria queda para pruebas y para un servidor sin PostgreSQL.

**Reproducción:** `test_two_api_processes_reject_the_same_signed_request` arma dos apps con `_from_environment` sobre la misma base. Antes del arreglo la segunda aceptaba el nonce que la primera ya había usado (`assert True is False`).

**Número de migración:** al lote se le asignaron los números 520 a 524, que son del carril SQLite, y este cambio no usa ninguno. p009 es el siguiente número libre del carril `pg`, verificado contra la rama base y contra `lote-30`, el otro lote de sincronización de la ronda, que no agrega migraciones `pg`. Antes del merge hay que confirmar que ningún otro lote haya tomado p009.

**No verificado aquí:** no hay PostgreSQL en esta máquina (sin `SPJ_TEST_PG_DSN`). El DDL de p009 y el almacén se probaron sobre SQLite, con un adaptador que convierte `%s` → `?`. La prueba contra PostgreSQL real (`test_device_nonces_pg.py`: dos réplicas, idempotencia y reversa) corre en el job `central-postgres` del CI.

### 3. Respaldo de secretos en claro — DESCARTADO

**Evidencia:** las líneas que citaba el intent (`encrypted_local_secret_store.py:159-181` en la versión anterior) escribían y leían la llave «sin DPAPI (protección reducida)». Esas líneas se reemplazaron en `a971e345` (2026-11-05, SDLC-ARQ-INST-003). Hoy, en Windows sin pywin32, `_require_dpapi()` lanza `SecretStoreUnavailableError` y la llave nunca se escribe ni se lee en claro (`encrypted_local_secret_store.py:47-56, 187-220`). Lo cubren `test_without_os_protection_the_key_is_never_written` y `test_existing_key_is_not_used_without_os_protection`. Cuando el Administrador de credenciales falla, `default_secret_store.py` sigue cayendo al archivo, pero ese archivo es el mismo almacén cifrado, que falla cerrado sin DPAPI.

**Prueba de regresión nueva:** cubre el recorrido completo de `build_default_secret_store` con el cofre roto. Sin pywin32 lanza y no deja ningún `master.key`; con DPAPI la llave queda protegida y el secreto no aparece en claro en el archivo. Pasa igual antes y después, porque el defecto ya estaba cerrado.

**Fuera de Windows** la llave se guarda como archivo con permisos 0600. Ese camino sólo se usa en desarrollo y CI, ya que el instalador y la estación son Windows y el servidor central no usa este almacén. No se cambió nada en él.

## Pruebas finales

- `python -m compileall -q .` → rc 0.
- Arquitectura (corridas por archivo): `test_station_never_talks_to_postgresql` 3, `test_single_authentication_system` 5, `test_security_writes_publish` 7, `test_cash_register_security_foundation` 4, `test_no_schema_changes_outside_migrations` 1, `test_standalone_migrations_registered` 2, `test_frontend_infrastructure_imports_ratchet` 2. Todo verde.
- `tests/unit/security tests/unit/central_sync tests/integration/central_sync tests/integration/central_pg` → 386 pasan y 8 se saltan (las de `central_pg`, por falta de PostgreSQL).
- `tests/integration/sync/test_replication_recovery_gap.py`, `test_replication_transport_worker.py`, `tests/unit/central_sync/test_central_health_and_backup.py`, `tests/unit/security/test_redaction_filter_installed.py`, `tests/unit/software_distribution/test_schema_versions.py` → todo verde.
- Fallos preexistentes: ninguno en las rutas corridas.

## Revisión del diff (permisos, sesiones, secretos, datos)

- El 401 sigue siendo genérico y el cuerpo de la respuesta no repite la credencial. El 429 posterior a la autenticación no revela si la estación existe, porque sólo se alcanza ya autenticado.
- Para que el conteo de fallos por dirección use la IP real del cliente se necesita `--proxy-headers --forwarded-allow-ips 127.0.0.1` detrás de Caddy, y eso ya está en `deploy/central/spj-central.service`. Sin esas banderas, todos los fallos se contarían contra 127.0.0.1. Ese contador sólo crece con credenciales inválidas, así que una estación legítima no se ve afectada salvo que comparta NAT con un atacante (riesgo aceptado).
- Los endpoints firmados de `/devices/*` siguen sin tope por estación, igual que antes. Queda fuera del alcance del intent.

## Bloqueos y preguntas

Ninguno. Pendiente de coordinación: confirmar p009 en el carril `pg` frente a otros lotes antes del merge.
