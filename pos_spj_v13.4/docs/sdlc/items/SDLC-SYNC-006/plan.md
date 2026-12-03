# SDLC-SYNC-006 — Plan de implementación

- **Spec:** `items/SDLC-SYNC-006/spec.md` (aprobado el 2026-12-02, opción a) en D1–D6)
- **Rama:** `sdlc/sdlc-sync-006` desde `claude/erp-financial-bounded-context-uqxz6b` @ `d217f8c4` (ya incluye `fix/integracion-ronda-3` y `fix/sdlc-wa-016`, PR #350)
- **Estado:** aprobado (2026-12-02, Alfred: plan y desviaciones DV1–DV6 tal cual)

Rutas relativas a `pos_spj_v13.4/`.

## Línea base

Corrida en el worktree `spj-wt/sync-006` antes de tocar nada, con `QT_QPA_PLATFORM=offscreen` y `PYTHONPATH` = `pos_spj_v13.4`.

- **Regresión T0 y seguridad** (`tests/integration/security/test_permission_query_service.py`, `tests/unit/central_sync`, `tests/integration/central_sync`, `tests/integration/bootstrap/test_outbox_drain_coverage.py`, `tests/integration/security`, `tests/unit/security`): **542 passed**, 0 fallos (6 min).
- **`tests/integration/central_pg`:** 6 skipped (no hay PostgreSQL local; corren sólo en el job `central-postgres`).
- **`tests/architecture`** (sin `test_uuidv7_cutover_protection.py`): **964 passed, 18 xfailed, 1 xpassed**, 0 fallos (16 min). El xpassed es `test_whatsapp_runtime_imports`, que sigue en `known_failures.txt` hasta SDLC-CORE-013.
- No hay fallos previos en los módulos afectados.

## Desviaciones del spec que necesitan aprobación

Al medir el código contra el spec salieron seis diferencias. Ninguna cambia D1–D6; ajustan cómo se cumplen.

| # | Qué dice el spec | Qué encontré | Propuesta |
|---|---|---|---|
| DV1 | `unlock_user` publica la foto del usuario (`services/user_security_service.py:66`) | El desbloqueo sólo cambia `intentos_fallidos`, `bloqueado_hasta` y `locked_reason` (`:92-98`), que D5 prohíbe replicar. La foto saldría idéntica. Además, el spec pone «activo/bloqueado» en la foto del usuario, pero también prohíbe `bloqueado_hasta`. | La foto del usuario lleva `activo`, no el bloqueo por contraseña. `unlock_user` no publica; la guardia del criterio 2 lo admite con su motivo. |
| DV2 | La lista de escritores no incluye el alta y el cambio de nombre de roles | `RoleManagementService.save_role` (`application/configuracion/settings_services.py:145`) escribe `roles` (`settings/user_directory_repository.py:153-180`) y, al renombrar, también `usuarios.rol`. | `save_role` publica la foto del rol. Las fotos de usuario llevan el rol por id, así que renombrar no obliga a republicar usuarios. |
| DV3 | `base_version` entero = versión del central | La estación no conoce las versiones del central: la bajada es SDLC-ARQ-SYNC-003, que aún no existe. | Cada foto lleva `base_event_id`, el `event_id` de la última foto de ese agregado que **esta** estación publicó (se lee de `security_outbox`). El central abre `SECURITY_CONCURRENT_CHANGE` si no coincide con el `event_id` de la versión vigente. Con la bajada, se pasa a la versión del central. |
| DV4 | El inventario inicial se acepta «una vez por estación» | Para saber si ya llegó, el central necesita guardarlo, y el spec no dice dónde. | `p008` agrega `sync_stations.security_baseline_run_id`. Todas las fotos de un inventario llevan el mismo `baseline_run_id`; el primero queda registrado y uno distinto va a cuarentena. |
| DV5 | Consulta «en el instante T» | `central_org_units` (`p005`) guarda sólo el estado actual, sin historia. | Las asignaciones con ámbito `ORG_UNIT` se evalúan con el árbol actual de unidades; la historia del árbol queda como limitación documentada, sin ítem nuevo salvo que lo pidas. |
| DV6 | `usuarios_sucursales` en la lista de tablas con escritor | No hay escritor en `backend/` ni `frontend/`: sólo la siembran migraciones y `scripts/`. | Se replica leyendo (va en la foto del usuario y en el inventario inicial); la guardia cubre la tabla igual. |

## Pasos

| # | Archivo(s) | Cambio | Verificación del paso |
|---|---|---|---|
| 1 | `tests/integration/security/test_security_writers_regression.py` (nuevo) | Prueba de regresión T0. Sobre una base temporal migrada con el motor oficial, corre cada orquestador de hoy y fija las filas que deja en `usuarios`, `roles`, `rol_permisos`, `usuario_permisos`, `usuario_sucursal_permisos` y `user_role_assignments`. Orquestadores: `UserManagementService.save_user`/`set_user_active`, `RoleManagementService.save_role`, `SaveRolePermissionsUseCase`, `SaveUserPermissionsUseCase`, `RoleAssignmentService.assign`/`revoke`, `CreateInitialOwnerUseCase`. | Pasa **antes** de tocar código y sigue pasando al final. |
| 2 | `migrations/standalone/485_security_outbox.py`, `backend/infrastructure/db/migrations/engine.py`, `migrations/MIGRATION_LOG.md`, `tests/integration/migrations/test_485_security_outbox.py` | Tabla `security_outbox`, con las columnas de `org_outbox` y un índice por `created_at`; `replication_stations.security_baseline_at`. Se registra en el motor. | Base nueva y base migrada hasta 484: el mismo esquema, `foreign_key_check` vacío, `integrity_check` ok, 0 migraciones en la segunda corrida. Guardia de esquema fuera de pytest. |
| 3 | `backend/domain/security/replication_snapshot.py`, `tests/unit/security/test_replication_snapshot.py` | `UserSecuritySnapshot`, `RoleSnapshot` y `RoleAssignmentSnapshot` congelados; `merge_restrictive(a, b)`; `FORBIDDEN_FIELDS` (`password_hash`, `intentos_fallidos`, `bloqueado_hasta`, `locked_reason`), que la construcción rechaza. | Pruebas sin base: revocada en una gana; inactivo gana; intersección de sucursales; un campo prohibido lanza error. |
| 4 | `backend/application/security/security_change_publisher.py`, `tests/integration/security/test_security_change_publisher.py` | `SecurityChangePublisher(conn)` con `publish_user`, `publish_role` y `publish_assignment`. Lee el estado, arma la foto y escribe el sobre canónico en `security_outbox` con `base_event_id` (DV3), en la conexión del llamador y sin hacer commit. Un id de usuario que no es UUIDv7 queda en el outbox con `LEGACY_USER_ID` y no se sube. | Foto correcta por agregado; `base_event_id` encadena; sin commit propio. |
| 5 | `application/configuracion/settings_services.py`, `infrastructure/desktop/configuracion_factory.py` | `UserManagementService` y `RoleManagementService` reciben el publicador y lo llaman en `save_user`, `set_user_active` y `save_role` (DV2). | Criterio 1: una fila por cambio; si la transacción se revierte, cero filas. La regresión del paso 1 sigue igual. |
| 6 | `application/use_cases/save_role_permissions_use_case.py`, `application/use_cases/save_user_permissions_use_case.py` | Publican el rol o el usuario después de `grant`/`revoke` y `set`/`clear`/`set_branch`/`clear_branch`. Es una foto por guardado, no una por fila. | Criterio 1 por caso de uso; la regresión sigue igual. |
| 7 | `application/security/role_assignment_service.py` | `assign` y `revoke` publican la asignación. | Criterio 1; la regresión sigue igual. |
| 8 | `security/provisioning/create_initial_owner_use_case.py` | Publica el usuario dueño. | Criterio 1; la regresión sigue igual. |
| 9 | `tests/architecture/test_security_writes_publish.py` (nuevo) | Guardia del criterio 2: escritura SQL a las 7 tablas sólo en archivos con un llamador del publicador o en la lista de excepciones con motivo: `user_credentials.py` (contraseña, D5), `hr/employee_repository.py:144` (`personal_id`, no es permiso), `user_security_service.py` (bloqueo por contraseña, DV1) y los repositorios cuyo orquestador publica. Guardia del criterio 3 sobre los payloads. | Pasa; falla con un archivo sembrado en cada guardia. |
| 10 | `backend/infrastructure/sync/replication_sources.py`, `tests/integration/bootstrap/test_outbox_drain_coverage.py` | `ReplicationSource("security", "security_outbox", "user")` y la tabla en `REPLICATION_ONLY_OUTBOXES`. | Criterio 4: el motor sube la fila con sobre canónico; la prueba de cobertura la reconoce. |
| 11 | `backend/application/security/security_baseline.py`, `backend/infrastructure/sync/station_transport.py`, repositorio de `replication_stations` | `SecurityBaselineUseCase.run(conn, station_id)`: una foto por usuario, rol y asignación, con `baseline=true` y un `baseline_run_id` (DV4); marca `security_baseline_at`. Se llama una vez al inicio del ciclo de replicación (`station_transport.py:117`) si la marca está vacía. | Primera corrida: N filas; segunda: 0. Sin contraseñas. |
| 12 | `backend/domain/sync/station_capabilities.py`, `backend/application/sync/central_ingestion.py`, `tests/unit/central_sync/test_station_capabilities_quarantine.py` | `"security"` en `CONFIGURATION`. Excepción del inventario inicial: se acepta desde cualquier estación enrolada sólo con `baseline=true` y el primer `baseline_run_id` de la estación (DV4); con otro, cuarentena. | Criterio 5: desde POS, cuarentena `CAPABILITY_NOT_ALLOWED`; desde ADMIN se acepta; el primer inventario se acepta y el segundo va a cuarentena. |
| 13 | `backend/application/sync/central_projection.py`, `tests/unit/central_sync/memory_inbox.py` (puerto en memoria), `tests/unit/central_sync/test_central_security_projection.py` | Eventos `SECURITY_*_SNAPSHOT`; traductores puros; métodos de puerto `append_security_version`, `current_security_version` y `security_identity_by_name`; `SUPERSEDED`, `DEPENDENCY_MISSING`, `SECURITY_CONCURRENT_CHANGE` con la versión restrictiva y `SECURITY_IDENTITY_COLLISION` (sin conflicto si el rol está en `SYSTEM_ROLE_UUIDS`). | Criterios 6, 7 y 8 sobre el puerto en memoria. |
| 14 | `migrations/pg/p008_central_security.py`, `engine.py` (`PG_MIGRATIONS`), `backend/infrastructure/central/projection_repository.py`, `tests/integration/central_pg/test_security_projection_pg.py` | `central_security_versions`, vistas, índices, exclusión sin traslape y `sync_stations.security_baseline_run_id`, más la implementación PostgreSQL del puerto. Reversa `p008_down`. | Criterio 11 en el job `central-postgres` (sólo CI: aquí no hay PostgreSQL; localmente se salta). Las pruebas del paso 13 corren también contra esta implementación en CI. |
| 15 | `backend/infrastructure/central/security_permission_repository.py`, `backend/application/sync/central_permission_query.py`, `tests/unit/central_sync/test_central_permission_query.py` | `CentralPermissionRepository(reader, as_of)` con el mismo puerto de lectura que `SqlitePermissionRepository`, sobre un lector de versiones (en PostgreSQL y en memoria). `CentralPermissionQuery.has_permission` → GRANTED/DENIED/UNKNOWN con `explanation` y `versions`. Reusa `PermissionQueryService` sin tocar la precedencia. | Criterio 9: tabla de casos comparada contra `PermissionQueryService` local sobre la misma base temporal. Criterio 10: T1−1 s GRANTED, T1+1 s DENIED; usuario desconocido → UNKNOWN. |
| 16 | `tests/integration/central_sync/test_security_replication_end_to_end.py` | Extremo a extremo con el arnés de `test_sync_api_end_to_end.py`: una estación ADMIN cambia un rol, se replica, se proyecta y `has_permission` lo refleja desde su instante. | Criterio 12; la guardia de SDLC-ARQ-HYB-004 sigue pasando. |
| 17 | `docs/sdlc/items/SDLC-SYNC-006/build-report.md`, `BACKLOG.md` | Reporte con la tabla criterio → prueba y los resultados finales. Etapa `en-test`. | Corrida final: la regresión T0, las pruebas nuevas, `tests/architecture` y `compileall`. |

Cada paso es un commit `feat|test(security|sync): … [SDLC-SYNC-006]`.

## Archivos que NO se tocan

- `backend/application/security/permission_query_service.py`: la precedencia se reutiliza tal cual. Si hiciera falta cambiarla, me detengo.
- `backend/security/authentication/user_credentials.py` y `update_password_hash`: las contraseñas no se replican (D5).
- `services/user_security_service.py`: no publica (DV1).
- `database/conexion.py`, `scripts/seed_demo.py` y `scripts/release/ci_data_marker.py`: escritores legacy y de siembra fuera de `backend/`/`frontend/`. Los datos que dejen los recoge el inventario inicial.
- Shims de `CLAUDE.md` (finanzas, WhatsApp) y el carril de bajada (SDLC-ARQ-SYNC-003).
- `tests/known_failures.txt`: no se agrega nada.

## Migraciones

- **485 (SQLite):** aditiva. Se prueba con el motor oficial sobre dos bases en el scratchpad, una nueva y una migrada hasta 484; nunca sobre un `.db` real. Reversa: borrar `security_outbox` y dejar nula la columna, o quitarla con `ALTER TABLE … DROP COLUMN`; los datos de seguridad no se tocan.
- **p008 (PostgreSQL):** aditiva. Se prueba en el job `central-postgres` (corre sobre `p001…p007` y la segunda vez no hace nada). Reversa `p008_down`: borra las vistas, la tabla y la columna; los hechos siguen en `sync_inbox` y se reproyectan.

## Criterio de terminado

| Criterio | Prueba |
|---|---|
| 1 | `test_security_change_publisher.py` más una prueba por orquestador (pasos 5–8) |
| 2, 3 | `tests/architecture/test_security_writes_publish.py`, cada guardia con su archivo sembrado |
| 4 | `test_outbox_drain_coverage.py` y la prueba del paso 10 |
| 5 | `test_station_capabilities_quarantine.py` (casos nuevos) |
| 6, 7, 8 | `test_central_security_projection.py` y `test_replication_snapshot.py` |
| 9, 10 | `test_central_permission_query.py` |
| 11 | `test_485_security_outbox.py`; `test_security_projection_pg.py` (CI) |
| 12 | `test_security_replication_end_to_end.py` |
| Regresión T0 | `test_security_writers_regression.py` y las 8 pruebas del spec, en verde antes y después |

Riesgo de ejecución: las pruebas de PostgreSQL (paso 14) sólo corren en CI. Si el job `central-postgres` sigue en rojo por las dependencias faltantes del runner (pendiente de la ronda 3), el criterio 11 queda verificado sólo en la parte SQLite hasta que se corrija.
