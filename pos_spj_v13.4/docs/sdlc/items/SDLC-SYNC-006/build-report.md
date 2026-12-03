# SDLC-SYNC-006 — Reporte de build

- **Rama:** `sdlc/sdlc-sync-006` (desde `0314f412`, plan aprobado con DV1–DV6)
- **Fecha:** 2026-12-02
- **Etapa:** `en-test`

Rutas relativas a `pos_spj_v13.4/`.

## Criterios de aceptación → prueba → resultado

| # | Criterio | Prueba | Resultado |
|---|---|---|---|
| 1 | Cada escritor publica en la misma transacción; con rollback, cero filas | `tests/integration/security/test_security_writers_publish.py` (12: save_user, set_user_active, save_role alta/renombre, SaveRolePermissions, SaveUserPermissions global/sucursal, assign/revoke, CreateInitialOwner, aprovisionamiento; rollback por orquestador) y `test_security_change_publisher.py::test_the_publisher_never_commits` | pasa |
| 2 | Guardia: escritura a las 7 tablas sólo por quien publica | `tests/architecture/test_security_writes_publish.py` (real + 3 archivos sembrados: escritor nuevo, importador nuevo de un repositorio escritor, excepción fuera de su motivo) | pasa |
| 3 | Ningún payload con `password_hash`/`intentos_fallidos`/`bloqueado_hasta` | `test_security_writes_publish.py::test_no_outbox_payload_can_carry_passwords_or_lockouts` + sembrado; `test_replication_snapshot.py` (rechazo a cualquier profundidad); `test_security_change_publisher.py::test_no_payload_carries_passwords_or_lockouts`; e2e | pasa |
| 4 | El motor sube `security_outbox` con sobre canónico; cobertura sólo-replicación | `tests/integration/central_sync/test_security_replication_source.py`; `tests/integration/bootstrap/test_outbox_drain_coverage.py` (`security_outbox` → `security`) | pasa |
| 5 | Desde POS → cuarentena; desde ADMIN se acepta; inventario inicial una vez | `tests/unit/central_sync/test_station_capabilities_quarantine.py` (3 casos nuevos); `test_security_projection_pg.py::test_a_pos_baseline_is_accepted_once` (CI) | pasa (memoria); PG sólo en CI |
| 6 | Duplicado → una versión; más vieja → SUPERSEDED; asignación antes que su usuario → DEPENDENCY_MISSING y se proyecta sola | `tests/unit/central_sync/test_central_security_projection.py` | pasa |
| 7 | `base` distinta → `SECURITY_CONCURRENT_CHANGE` y rige lo más restrictivo | `test_central_security_projection.py` (3 casos) + `tests/unit/security/test_replication_snapshot.py` (revocación gana, inactivo gana, intersección de sucursales) | pasa |
| 8 | Mismo nombre, otro id → `SECURITY_IDENTITY_COLLISION`; rol de sistema no | `test_central_security_projection.py` (3 casos) | pasa |
| 9 | `has_permission` = `PermissionQueryService` local sobre el mismo estado | `tests/unit/central_sync/test_central_permission_query.py` (6 usuarios × 2 sucursales × 4 códigos: rol, excepción de usuario que revoca, de sucursal que restituye, acceso total, ORG_UNIT con herencia, asignación vencida y revocada) | pasa |
| 10 | T1−1 s GRANTED, T1+1 s DENIED; sin versión → UNKNOWN | `test_central_permission_query.py` (3 casos, incluye baja = DENIED `USUARIO_INACTIVO`) | pasa |
| 11 | 485 y p008 aditivas, idempotentes | `tests/integration/migrations/test_485_security_outbox.py` (3) + corrida en scratchpad (abajo); `tests/integration/central_pg/test_security_projection_pg.py` (p008, CI) | 485 pasa; **p008 sin verificar aquí** (sin PostgreSQL local; se salta) |
| 12 | Extremo a extremo ADMIN → API → proyección → consulta, sin PostgreSQL en la estación | `tests/integration/central_sync/test_security_replication_end_to_end.py` (2) | pasa |
| T0 | Regresión de los escritores | `tests/integration/security/test_security_writers_regression.py` (9), en verde ANTES del primer cambio de producción (commit `22cc85c9`) y al final, con los servicios armados con el publicador | pasa |

## Commits

`22cc85c9` regresión T0 · `004b9a8e` migración 485 · `48a1fc2c` fotos y `merge_restrictive` · `e6135215` publicador · `2d5fc2d9` usuarios/roles publican · `e4609b5d` permisos de rol y de usuario · `d8cbce7d` asignaciones · `3f9f878c` dueño + pruebas del criterio 1 · `6e1692a8` guardias · `ee6fe817` fuente de replicación · `1ceb9ad6` inventario inicial · `350eff27` capacidades e inventario único · `412bca20` proyección · `63f3cd22` p008 + repositorio PG · `9c71ceea` consulta en un instante · `e641ba75` extremo a extremo · (este reporte).

## Migraciones y cómo se probaron

- **485 `security_outbox`** (SQLite): tabla con las columnas de `org_outbox` + `status`, índices por `created_at` y por agregado, `replication_stations.security_baseline_at`. Registrada en `backend/infrastructure/db/migrations/engine.py` y `migrations/MIGRATION_LOG.md`. Motor oficial sobre dos bases del scratchpad (`…/scratchpad/sync006/m485_*`): base nueva → `foreign_key_check` vacío, `integrity_check` ok, 2ª corrida 0 migraciones; base migrada hasta 484 con una estación registrada → la 485 ejecuta 1, 2ª corrida 0, mismo esquema que la nueva, columna nula, `foreign_key_check` vacío, `integrity_check` ok. Guardia de esquema (`test_no_create_or_alter_table_outside_migrations`) corrida fuera de pytest: OK. Nunca sobre un `.db` real.
- **p008 `central_security`** (PostgreSQL): `central_security_versions` con exclusión `tstzrange` sin traslape (necesita `btree_gist`, se crea en `public`), vistas de lo vigente, `sync_stations.security_baseline_run_id`, reversa `p008_down`. Registrada en `PG_MIGRATIONS` y en `MIGRATION_LOG.md`. **No verificada localmente**: sus pruebas sólo corren en el job `central-postgres`.

## Corrida final vs. línea base

| Suite | Línea base | Final |
|---|---|---|
| Regresión T0 + seguridad (`tests/integration/security`, `tests/unit/security`, `tests/unit/central_sync`, `tests/integration/central_sync`, `test_outbox_drain_coverage.py`) + nuevas (`tests/integration/migrations`, `tests/integration/central_pg`, `tests/integration/sync/test_replication_transport_worker.py`) | 542 passed, 6 skipped (central_pg) | **640 passed, 7 skipped**, 0 fallos (9 min). Los 7 son `tests/integration/central_pg` (incluye el módulo nuevo) |
| `tests/architecture` (sin `test_uuidv7_cutover_protection.py`) | 964 passed, 18 xfailed, 1 xpassed | **971 passed, 18 xfailed, 1 xpassed**, 0 fallos (17 min); +7 = la guardia nueva `test_security_writes_publish.py`. El xpassed sigue siendo `test_whatsapp_runtime_imports` |
| `python -m compileall -q .` | — | sin errores |

`tests/known_failures.txt` no se tocó.

## Desviaciones durante el build

Ninguna cambia D1–D6 ni DV1–DV6; son decisiones de implementación que el revisor debe conocer:

1. **SQL del publicador en infraestructura.** El plan ponía al publicador en `application/`; las lecturas y la escritura del outbox quedaron en `backend/infrastructure/db/repositories/security/security_outbox_repository.py` (regla 13 de `CLAUDE.md`). El publicador sólo arma la foto.
2. **Composición en `frontend/desktop/modules/configuracion/configuracion_routes.py`.** Los servicios de usuarios y roles se construyen ahí, no en `configuracion_factory.py`; se cambió sólo para pasar `repos.security_publisher` (sin SQL ni reglas).
3. **`backend/security/provisioning/create_initial_owner_use_case.py` importa el publicador de `backend/application/`.** Es la primera dependencia `backend/security → backend/application`; no hay guardia que la prohíba y no crea ciclos.
4. **Ids legacy.** Además de `LEGACY_USER_ID` se usa `LEGACY_ROLE_ID` (rol o asignación con id no UUIDv7). `ReplicationSource` ganó `local_only_statuses`: esas filas no se suben.
5. **Concurrencia (DV3) por estación.** Hay conflicto si DESPUÉS de la versión `base_event_id` existe alguna versión de OTRA estación (si `base` es nula, cualquiera). Una cadena de la misma estación nunca choca y una foto idéntica a la vigente no abre conflicto (inventario inicial repetido entre estaciones). SUPERSEDED se mide por estación con `source_version` guardada en cada versión, no con `last_projected_event`.
6. **`merge_restrictive` con rol principal o sucursal propia distintos** deja ambos en nulo (sin permisos de rol hasta resolver); el rol fusionado conserva el nombre de la versión vigente; una asignación con usuario, rol o ámbito distintos queda revocada.
7. **Inicio de vigencia.** `changed_at` de la estación; si es anterior a la vigente se ajusta a su inicio para no traslapar.
8. **Consulta central.** Un usuario inactivo en T da `DENIED` (`USUARIO_INACTIVO`), como SDLC-SEC-002. La vigencia de las asignaciones se evalúa con la fecha UTC de T dentro de `CentralPermissionRepository` (porque `AccessScopeResolver` usa la fecha de hoy y no se toca). `roles.activo` no se usa para resolver, igual que en local.
9. **Inventario inicial desde ADMIN.** Una estación ADMIN ya tiene `CONFIGURATION`, así que no se le registra `security_baseline_run_id`; la regla «una sola vez» aplica a estaciones sin esa capacidad.
10. **Eventos del contexto.** `backend/domain/security/events.py` (`SecurityEvents`) existe para que `test_outbox_drain_coverage.py` verifique que nadie suscribe esos eventos.
11. **p008 depende de `btree_gist`.** Si el servidor central no permite crear la extensión (es de confianza desde PG 13), p008 falla y hay que crearla a mano.

## Defectos y riesgos fuera de alcance (para el backlog)

- **Escritores legacy sin publicar** (por diseño del plan): `database/conexion.py`, `scripts/seed_demo.py`, `scripts/release/ci_data_marker.py`. Lo que dejen lo recoge sólo el inventario inicial; un cambio posterior por esas vías no llega al central.
- **`usuarios_sucursales` sin escritor** en `backend/`/`frontend/` (DV6): no hay pantalla para administrar sucursales asignadas.
- **`workspace_query_service.py` arma `UserManagementService`/`RoleManagementService` sin publicador** (sólo para lecturas). Si alguien escribe por ahí no publicaría; la guardia del criterio 2 no lo detecta porque el servicio sí puede publicar.
- **Historia del árbol de unidades** (DV5): `central_org_units` guarda sólo el estado actual.
- **Zona horaria de la vigencia de asignaciones**: fechas de calendario evaluadas en UTC en el central y en hora local en la estación; alrededor de la medianoche pueden diferir.
- **Pantalla de conflictos** para `SECURITY_CONCURRENT_CHANGE`/`SECURITY_IDENTITY_COLLISION`: SDLC-ARQ-SYNC-002.
- **p008 y el job `central-postgres`**: si el job sigue en rojo por las dependencias del runner (ronda 3), el criterio 11 en PostgreSQL queda sin verificar.
