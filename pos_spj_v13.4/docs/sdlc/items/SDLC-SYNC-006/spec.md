# SDLC-SYNC-006 — Especificación

- **Intent:** `items/SDLC-SYNC-006/intent.md` (aprobado el 2026-12-02)
- **Nivel:** T0
- **Estado:** aprobado (2026-12-02, Alfred: opción a) en D1–D6)
- **Código de referencia:** rama `fix/integracion-ronda-3` (tip `ab94c528`), que trae SDLC-SEC-003 y la replicación de las rondas anteriores. El build parte de la base después de integrarla. Rutas relativas a `pos_spj_v13.4/`.

## Comportamiento esperado

El central guarda una réplica con historia de quién puede hacer qué y dónde. Sirve para responder una pregunta: **«¿el usuario U tenía el permiso P en la sucursal S en el instante T?»**. La respuesta incluye cómo se resolvió y qué versión de cada regla se usó. SDLC-SEC-007 hace esa pregunta por cada evento; SDLC-ARQ-SYNC-003 (bajada) parte de este mismo modelo.

Qué se replica (lo que hoy concede o quita un permiso, `backend/application/security/permission_query_service.py:1-45`):

| Agregado | Fuente local | Contenido de la foto |
|---|---|---|
| Usuario | `usuarios` + `usuarios_sucursales` + `usuario_permisos` + `usuario_sucursal_permisos` | id, usuario, nombre, rol principal (por id), sucursal propia, sucursales asignadas, activo/bloqueado, excepciones por usuario y por sucursal con su bandera `permitido` |
| Rol | `roles` + `rol_permisos` | id, nombre, activo, conjunto de códigos `MODULO.accion` concedidos |
| Asignación de rol con ámbito | `user_role_assignments` (migración 353) | la fila completa, con vigencia, estado, motivo, quién la otorgó y quién la revocó |

**Nunca se replican** `password_hash`, intentos fallidos ni datos de sesión (D5).

Casos:

1. **Cambio normal con conexión.** Un administrador cambia un rol en una estación ADMIN. En la misma transacción se escribe la foto del rol en `security_outbox`. El motor de replicación la sube, el central la acepta y abre una nueva versión del rol, vigente desde el momento del cambio. La versión anterior se cierra; no se borra.
2. **Reintento o duplicado.** El mismo hecho llega dos veces (timeout, reinicio). La bandeja lo deduplica por `event_id` (`sync_inbox`) y la proyección no abre una segunda versión.
3. **Estación sin conexión por días.** Sigue la regla de autoridad D1: el central manda. Ver el caso 7.
4. **Fuera de orden.** Una foto más vieja que la última proyectada del mismo agregado y la misma estación queda `SKIPPED/SUPERSEDED`, como en crédito, puntos y unidades organizacionales (`backend/application/sync/central_projection.py:26-29`). Una asignación de rol que nombra un usuario o un rol que aún no llega queda en `DEPENDENCY_MISSING` y se reintenta sola.
5. **Mismo usuario o rol desde dos estaciones (multi-sucursal).**
   - Los roles de sistema tienen el mismo UUID en toda instalación (`backend/shared/ids.py:130-144`, `SYSTEM_ROLE_UUIDS`), así que se reconocen sin ambigüedad.
   - Un usuario o un rol propio con el mismo nombre pero id distinto, venido de otra estación, abre el conflicto `SECURITY_IDENTITY_COLLISION` en `sync_conflicts` (D3). No se fusiona solo.
6. **Estación sin permiso para administrar.** Una foto de seguridad que llega de una estación sin la capacidad `CONFIGURATION` (es decir, que no es ADMIN) va a cuarentena `CAPABILITY_NOT_ALLOWED`, con la regla de SDLC-SEC-003. La única excepción es el inventario inicial (D4).
7. **Dos cambios concurrentes al mismo agregado** (dos estaciones, o una sin conexión que trae un cambio viejo). Cada foto lleva la versión del central sobre la que se hizo (`base_version`).
   - Si coincide con la vigente, se acepta.
   - Si no, se abre el conflicto `SECURITY_CONCURRENT_CHANGE` y, mientras el administrador lo resuelve, rige **lo más restrictivo de las dos versiones**: la intersección de permisos, el estado inactivo o bloqueado gana, y una revocación gana a una concesión. Nunca gana simplemente la última.
8. **Primera conexión de una estación que ya tenía usuarios** (todas las instalaciones de hoy). Envía una sola vez su inventario inicial (`SECURITY_BASELINE`), marcado como tal. Esas fotos entran como versión inicial si el central no conoce el agregado; si ya lo conoce, se compara y se aplica el caso 5 o el 7.
9. **Consulta en un instante.** `has_permission(U, P, S, T)` usa las versiones vigentes en T de:
   - el usuario;
   - sus roles: el principal más las asignaciones con ámbito cuyo ámbito cubre S, usando `central_org_units` de `p005`;
   - las excepciones.

   La resolución es la misma de `PermissionQueryService`: rol, luego usuario, luego sucursal, gana lo más específico, y un rol de acceso total da `*`. Responde CONCEDIDO, DENEGADO o DESCONOCIDO. DESCONOCIDO significa que el central no tiene versión del usuario en T; la consulta nunca concede por falta de datos.
10. **Usuario de baja con eventos pendientes.** La baja abre una versión inactiva desde su instante, y la consulta responde según la versión vigente en el instante de cada evento. Qué hace SEC-007 con un evento hecho con conexión perdida después de una revocación queda en SDLC-ARQ-OFF-001: vigencia de horas y alerta al reconectar.

## Diseño

**Contextos y capas.** Contexto `security`. No se crea un motor ni un canal nuevo: es una fuente más del motor de replicación (Slice 2).

- **`domain/security/replication_snapshot.py`** (puro):
  - fotos inmutables `UserSecuritySnapshot`, `RoleSnapshot` y `RoleAssignmentSnapshot`;
  - la regla «más restrictivo de dos versiones» para el caso 7;
  - `merge_restrictive(a, b)`, con pruebas sin base.
- **`application/security/security_change_publisher.py`:** `SecurityChangePublisher.publish_user(conn, user_id, *, actor, operation_id)`, más `publish_role` y `publish_assignment`. Lee el estado actual y escribe la foto en `security_outbox`, **en la misma transacción** que el cambio. Lo llama cada escritor de hoy:
  - `settings/user_directory_repository.py`: `save_user` en las líneas 68-109 y `set_user_active` en 114;
  - `security/role_permission_repository.py`: `grant` en 29 y `revoke` en 36;
  - `security/user_permission_repository.py`: `set`, `clear`, `set_branch` y `clear_branch`, líneas 40-71;
  - `security/role_assignment_repository.py`: `save`, línea 50;
  - `services/user_security_service.py`: `unlock_user`, línea 66;
  - `security/provisioning/create_initial_owner_use_case.py`.

  La llamada va en el caso de uso o servicio que orquesta cada escritor, no en el repositorio, igual que `org_unit_repository.emit` (`backend/infrastructure/db/repositories/organization/org_unit_repository.py:217-230`). `update_password_hash` no publica nada (D5).
- **`infrastructure/sync/replication_sources.py`:**
  - se agrega `ReplicationSource("security", "security_outbox", "user")` a `DEFAULT_SOURCES`;
  - `security_outbox` va a `REPLICATION_ONLY_OUTBOXES`, porque no tiene suscriptor local; la cobertura la verifica `tests/integration/bootstrap/test_outbox_drain_coverage.py`.
- **`application/security/security_baseline.py`:** `SecurityBaselineUseCase.run(conn, station_id)` escribe una vez la foto de cada usuario, rol y asignación, con `baseline=true`. Queda marcado en `replication_stations.security_baseline_at` (columna nueva; la tabla es de la migración 350) para no repetirse.
- **`domain/sync/station_capabilities.py`:**
  - se agrega `"security"` a `OWN_CONTEXTS_BY_CAPABILITY["CONFIGURATION"]`, línea 78;
  - el inventario inicial se admite desde cualquier estación enrolada sólo con `baseline=true` y una vez por estación (D4).
- **`application/sync/central_projection.py`:**
  - nuevos eventos: `SECURITY_USER_SNAPSHOT`, `SECURITY_ROLE_SNAPSHOT` y `SECURITY_ROLE_ASSIGNMENT_SNAPSHOT`;
  - traductores puros `security_user_rows`, `security_role_rows` y `security_assignment_rows`;
  - métodos nuevos del puerto `CentralProjectionRepository`: `append_security_version(kind, id, rows, effective_at, event_id, base_version)` y `current_security_version(kind, id)`.
- **`infrastructure/central/security_permission_repository.py`:** `CentralPermissionRepository(conn, as_of)` implementa el **mismo puerto de lectura** que `SqlitePermissionRepository` (`backend/infrastructure/db/repositories/security/permission_repository.py:38-166`): `user_role_name`, `user_is_active`, `role_permission_codes`, `user_overrides`, `branch_overrides`, `assigned_branch_ids`, `role_assignments`, `site_ids_under`… Cada método filtra las versiones vigentes en `as_of`.
- **`application/sync/central_permission_query.py`:** `CentralPermissionQuery.has_permission(user_id, code, branch_id, at) -> CentralPermissionDecision(status, explanation, versions)`. Construye `PermissionQueryService(CentralPermissionRepository(conn, at))` y reutiliza `explain_permissions`. **No se reescribe la regla de precedencia.**

**Contratos.**

- **Evento:** el sobre canónico de siempre (`event_id`, `operation_id`, `entity_id` = id del agregado, `user_id` = actor, `timestamp`), con este payload:
  ```
  {"snapshot": {...foto...}, "base_version": <int|null>, "changed_at": "<ISO UTC>", "baseline": false}
  ```
- **Errores de proyección:**
  - `ProjectionError` si la foto está incompleta;
  - `DEPENDENCY_MISSING` si falta el usuario o el rol;
  - `SUPERSEDED` si la versión es más vieja;
  - conflicto abierto en los casos 5 y 7, sin rechazar el hecho.
- **Consulta:** `CentralPermissionDecision.status ∈ {GRANTED, DENIED, UNKNOWN}`, con `explanation` (las capas que decidieron) y `versions` (event_id de cada versión usada).

**Flujo.**

```mermaid
flowchart LR
  UC[Caso de uso de seguridad] -->|misma transacción| SO[(security_outbox)]
  SO --> RO[ReplicationOutboxService]
  RO -->|sobre firmado| IN[central: sync_inbox + SEC-003]
  IN --> PR[CentralProjector security]
  PR --> HV[(central_security_versions)]
  PR -->|caso 5 / 7| CF[(sync_conflicts)]
  HV --> CQ[CentralPermissionQuery + PermissionQueryService]
  CQ --> S7[SDLC-SEC-007]
  HV -.-> B3[SDLC-ARQ-SYNC-003 bajada]
```

## Datos y migraciones

- **SQLite `485_security_outbox`** (aditiva):
  - `CREATE TABLE IF NOT EXISTS security_outbox`, con las mismas columnas que `org_outbox` (`id`, `event_name`, `aggregate_type`, `entity_id`, `payload_json`, `operation_id`, `created_at`, `status`);
  - un índice por `created_at`;
  - `ALTER TABLE replication_stations ADD COLUMN security_baseline_at TEXT` (nula = inventario inicial pendiente);
  - se registra en el motor oficial y en `MIGRATION_LOG.md`.
  - **Reversa:** basta borrar la tabla nueva y dejar la columna nula (o quitarla con `ALTER TABLE … DROP COLUMN`); los datos de seguridad no se tocan.
- **PostgreSQL `p008_central_security`** (aditiva, carril `pg`):
  - `central_security_versions(id UUID PK, kind TEXT CHECK IN ('USER','ROLE','ROLE_ASSIGNMENT'), aggregate_id UUID, version INT, effective_from TIMESTAMPTZ, effective_to TIMESTAMPTZ NULL, snapshot JSONB, restrictive BOOL, event_id UUID REFERENCES sync_inbox, source_station_id, received_at)`;
  - `UNIQUE(kind, aggregate_id, version)` y una exclusión para que dos versiones del mismo agregado no se traslapen;
  - vistas `central_security_users_current` y `central_security_roles_current`;
  - índice por `(kind, aggregate_id, effective_from)` para la consulta en un instante.
  - **Reversa:** `p008_down` borra las vistas y la tabla, y en el central no se pierde nada: los hechos originales siguen en `sync_inbox` y se reproyectan.
- **Datos existentes:** ninguna tabla local cambia. Los ids de usuario que no sean UUIDv7 viajan como hoy sin actor (`replication_sources.py:101-102`) y la foto de ese usuario no se puede proyectar. Queda en ERROR con motivo `LEGACY_USER_ID` y lo reporta el inventario inicial. **No verificado** cuántas instalaciones reales siguen sin el corte UUID (`migrations/standalone/200_uuid_identity_cutover.py`, que no está registrada en el motor).
- **Prueba de las migraciones:**
  - la 485, con el motor oficial sobre dos bases temporales: una copia del esquema migrado con la base y una nueva. Debe dar `foreign_key_check` vacío, `integrity_check` ok y 0 migraciones en la segunda corrida;
  - `p008` en el job `central-postgres`: corre sobre `p001…p007` y una segunda vez es no-op;
  - nunca sobre un `.db` real.

## Seguridad y auditoría

- Sólo las estaciones con capacidad `CONFIGURATION` (ADMIN) envían cambios de seguridad. El inventario inicial está acotado por el caso 8 y D4.
- Los permisos para cambiar usuarios y roles siguen siendo los locales de hoy (`CONFIGURACION.usuario.*`); este ítem no cambia quién puede administrar.
- La foto lleva el actor y el `operation_id` del cambio. El central guarda `source_station_id`, `received_at` y el `event_id`. Cada conflicto queda en `sync_conflicts` con el detalle de las dos versiones.
- Lo que nunca sale de la estación: `password_hash`, intentos, bloqueos temporales por contraseña y tokens. Una guardia lo verifica sobre el payload.

## Criterios de aceptación

1. Cada escritor listado en Diseño publica la foto de su agregado en `security_outbox` en la misma transacción. Si la transacción se revierte, no queda fila en el outbox (prueba por escritor sobre base temporal).
2. Una guardia de arquitectura falla si un módulo de `backend/` o `frontend/` escribe (`INSERT`/`UPDATE`/`DELETE`) en `usuarios`, `roles`, `rol_permisos`, `usuario_permisos`, `usuario_sucursal_permisos`, `usuarios_sucursales` o `user_role_assignments` sin pasar por un llamador de `SecurityChangePublisher`. Se prueba con un archivo sembrado.
3. Ningún payload de `security_outbox` contiene `password_hash`, `intentos_fallidos` ni `bloqueado_hasta`. Lo verifican una prueba y una guardia.
4. El motor de replicación toma `security_outbox` y lo sube con sobre canónico. `test_outbox_drain_coverage.py` lo reconoce como sólo-replicación.
5. Una foto de seguridad desde una estación sin `CONFIGURATION` va a cuarentena `CAPABILITY_NOT_ALLOWED`. Desde ADMIN se acepta. El inventario inicial se acepta una sola vez desde cualquier estación enrolada, y la segunda vez va a cuarentena.
6. Proyección:
   - el mismo hecho dos veces → una sola versión;
   - una foto más vieja → `SUPERSEDED`;
   - una asignación antes que su usuario → `DEPENDENCY_MISSING` y se proyecta sola cuando llega el usuario.
7. Un cambio con `base_version` distinta de la vigente abre `SECURITY_CONCURRENT_CHANGE` y la versión vigente pasa a ser la más restrictiva de las dos. Pruebas sobre `merge_restrictive`: un permiso concedido en una y revocado en otra queda revocado; inactivo gana; la intersección de sucursales asignadas.
8. Mismo nombre de usuario o de rol propio con id distinto desde otra estación → `SECURITY_IDENTITY_COLLISION`, sin fusión. Un rol de sistema con `SYSTEM_ROLE_UUIDS` desde dos estaciones no abre conflicto.
9. `CentralPermissionQuery.has_permission` da el mismo resultado que `PermissionQueryService` local sobre el mismo estado. Se prueba con una tabla de casos que cubre:
   - rol;
   - excepción de usuario que revoca;
   - excepción de sucursal que restituye;
   - rol de acceso total (`*`);
   - asignación con ámbito `ORG_UNIT` con herencia;
   - asignación vencida o revocada.
10. Consulta en un instante: con un permiso revocado en T1, una consulta en T1−1 s da GRANTED y en T1+1 s da DENIED. Para un usuario sin ninguna versión, la consulta da UNKNOWN y nunca GRANTED.
11. Migración 485 y `p008`: aditivas, idempotentes y probadas como dice «Datos y migraciones». `p008` corre en `tests/integration/central_pg` (job `central-postgres`).
12. Extremo a extremo (`tests/integration/central_sync`):
    1. una estación ADMIN cambia un rol;
    2. la replicación lo sube;
    3. el central lo proyecta;
    4. `has_permission` refleja el cambio desde su instante.

    Todo sin conexión directa del escritorio a PostgreSQL (guardia de SDLC-ARQ-HYB-004).

**Regresión antes del cambio (T0).** Estas pruebas se corren y quedan en verde **antes** de tocar código:
- `tests/integration/security/test_permission_query_service.py`, que fija la precedencia que el central va a reutilizar;
- `tests/unit/central_sync/test_central_projection.py`, `test_central_org_projection.py`, `test_central_projection_retry.py`, `test_central_ingestion.py` y `test_station_capabilities_quarantine.py`;
- `tests/integration/central_sync/test_sync_api_end_to_end.py`;
- `tests/integration/bootstrap/test_outbox_drain_coverage.py`.

Además se agrega una prueba nueva que fija hoy el resultado de los escritores de seguridad (filas resultantes en cada tabla) sobre base temporal, para comprobar que publicar no cambia lo que escriben.

## Riesgos y alternativas descartadas

- **Riesgo, un cableado olvidado:** un escritor nuevo que no publique deja al central desactualizado sin error visible. Se mitiga con la guardia del criterio 2.
- **Riesgo, conflictos masivos:** el inventario inicial de varias estaciones con los mismos usuarios creados a mano en cada una abre muchas `SECURITY_IDENTITY_COLLISION` la primera vez. Es lo correcto (hoy son personas distintas para el sistema), pero necesita una herramienta para resolverlas. La pantalla de conflictos es SDLC-ARQ-SYNC-002.
- **Riesgo, relojes:** `changed_at` viene del reloj de la estación. El central guarda también `received_at`. Qué tolerancia aplica SEC-007 se decide allá.
- **Descartado, replicar permisos efectivos ya resueltos** por usuario y sucursal: cada cambio de un rol obligaría a reemitir a todos sus usuarios, se pierde la explicación y se duplica la regla de precedencia.
- **Descartado, «gana el último»:** está prohibido por los requisitos §10 para datos con autoridad y podría elevar privilegios de una estación sin conexión.
- **Descartado, conexión directa de las estaciones a PostgreSQL:** lo prohíbe SDLC-ARQ-HYB-004.

## Decisiones que requieren aprobación

> **Aprobadas 2026-12-02 (Alfred):** opción a) en D1, D2, D3, D4, D5 y D6.

**D1. ¿Quién manda sobre los usuarios cuando una estación lleva días sin conexión?**
- a) **El central manda.** Los cambios de una estación son propuestas con `base_version`. Si chocan con otra versión, rige la más restrictiva hasta que el administrador resuelva el conflicto (casos 3 y 7). Sin conexión, la estación usa lo último que supo del central más sus cambios locales; SDLC-ARQ-OFF-001 fija la vigencia (horas).
- b) La estación donde se creó el usuario manda sobre él y el central sólo lo copia. No resuelve que dos estaciones editen al mismo usuario.
- c) Gana el cambio más reciente por reloj. Es simple, pero una estación con el reloj adelantado o un cambio viejo pueden elevar privilegios.
- **Recomiendo a):** cumple «nunca elevar privilegios por falta de servidor» (requisitos §11) y deja la bajada (SDLC-ARQ-SYNC-003) con una sola fuente.

**D2. ¿Qué se replica: las reglas o los permisos ya resueltos?**
- a) Las reglas (roles, excepciones, asignaciones) con historia. El central resuelve con el mismo `PermissionQueryService`.
- b) La foto de permisos efectivos por usuario y sucursal.
- **Recomiendo a)** (ver alternativas descartadas).

**D3. ¿Qué pasa con el mismo nombre de usuario o rol propio con id distinto en dos estaciones?**
- a) Conflicto para el administrador, sin fusión automática.
- b) Fusionar automáticamente por nombre de usuario.
- **Recomiendo a):** fusionar por nombre puede unir a dos personas distintas y heredar permisos ajenos.

**D4. ¿Desde qué estaciones se aceptan datos de seguridad?**
- a) Cambios sólo desde ADMIN (`CONFIGURATION`), más un inventario inicial único desde cualquier estación enrolada, para traer los usuarios que existen hoy.
- b) Sólo ADMIN, también para el inventario inicial. Los usuarios creados en estaciones POS (por ejemplo, el dueño creado al instalar) nunca llegarían al central.
- **Recomiendo a).**

**D5. ¿Se replican las contraseñas (hash)?**
- a) No en este ítem. El inicio de sesión sin conexión en otra estación lo decide SDLC-ARQ-OFF-001.
- b) Sí, el hash, para que cualquier estación pueda validar.
- **Recomiendo a):** el intent lo prohíbe sin decisión explícita y abre una superficie de ataque que este ítem no necesita.

**D6. Orden con SDLC-ARQ-SYNC-003 (bajada).**
- a) SDLC-ARQ-SYNC-003 pasa a depender de SDLC-SYNC-006 y baja las versiones de `central_security_versions`.
- b) Se hacen por separado, cada uno con su modelo.
- **Recomiendo a):** un solo modelo central de seguridad.
