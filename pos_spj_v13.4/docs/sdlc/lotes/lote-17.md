# Lote 17 — Activos (rama `fix/lote-17`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-18.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ASSET-001 | DESCARTADO (decisión) | — |
| SDLC-ASSET-002 | LISTO | `c99c50ac` |
| SDLC-ASSET-004 | LISTO | `c11e013f`, `1c38559a` |
| SDLC-ASSET-005 | LISTO | `d0ed62d7` |
| SDLC-ASSET-006 | LISTO (415, 416) | `51229614`, `11202d43` |
| SDLC-ASSET-007 | LISTO | `48add6e8`, `969af106` |

## SDLC-ASSET-001 — DESCARTADO por decisión
Respuesta del responsable: «construir la capa de escritura» (no ocultar). El módulo sigue visible
(`migrated_modules_navigation.py:216-219`); la construcción es SDLC-ASSET-010/011/012, fuera de este ítem. Sin cambio de código.

## SDLC-ASSET-002 — LISTO
Raíces pendientes declaradas (infra/esquema → ASSET-010), andamiaje con ruta correcta y escaneado,
guardia de tablas legacy, rutas (36 + permiso + capacidad), Design System real, Decimal con lista de baja
(`asset_commands.py`: 2 float → ASSET-003) y xfail estricto de alcance → ASSET-007.
Prueba: `tests/architecture/test_assets_guardrails_are_not_vacuous.py` (fallaba al importar: no existían
`PENDING_ASSET_ROOTS`/`LEGACY_ASSET_TABLES`; la lista de andamiaje apuntaba a rutas inexistentes).

## SDLC-ASSET-004 — LISTO
Copia de la BD real: 0 filas en las seis tablas. Migración 414: borra las vacías, conserva las que tengan filas
(decisión: al EAM cuando exista, ASSET-010). m000/060 sin reescribir. MIGRATION_LOG corregido.
Prueba: `tests/integration/test_asset_legacy_tables_retired.py` (3 de 4 fallaban). Se ajustaron 2 pruebas de
`test_clean_birth_guardrails.py` que fijaban la existencia de esas tablas.

## SDLC-ASSET-005 — LISTO
`visible_routes(capabilities, can)` exige el permiso propio de cada ruta (contrato de CRM) y el workspace pasa `presenter.can`.
Prueba: `tests/unit/assets/test_assets_route_permissions.py` (por ruta, usuario sólo con `ACTIVOS.ver`; 39 fallaban).

## SDLC-ASSET-006 — LISTO
Decisión «igual que Finanzas» = patrón de la 333: migración 415 siembra los 83 `ACTIVOS.*` en `system_owner` y `admin`;
no crea roles de §82. Copia BD real: 83 por rol. Prueba: `tests/integration/test_asset_permissions_seed.py` (6; fallaban).

## SDLC-ASSET-007 — LISTO
`AssetScopeResolver` sobre `BranchScopeQueryService` (escape `ACTIVOS.ver.empresa`); niveles COMPANY / BRANCH / vacío.
Todo método de consulta exige `scope`; tablero sin sucursal = sólo el alcance; OT/garantías/bajas por sucursal del activo.
Presentador resuelve por permiso; sin resolvedor, vacío. Prueba: `tests/unit/assets/test_asset_scope_enforcement.py`
(fallaba al importar) + guardia de §110 sin xfail. Integración: `tests/integration/test_asset_scope_resolver.py` (esquema real).

## Migraciones

- 416 `seed_asset_roles` (registrada; probada en memoria y sobre copia de la BD real).
- 415 `seed_asset_granular_permissions` (registrada; probada en memoria y sobre copia de la BD real).
- 414 `retire_legacy_asset_tables` (registrada en `engine.py`; probada en memoria y sobre copia de la BD real).

## Resultados

- `python -m compileall -q .`: sin errores.
- `tests/unit/assets tests/unit/security tests/unit/shell tests/integration/security tests/integration/shell`
  + 3 pruebas de integración de Activos + `tests/ui/test_route_sidebar_icons.py`: **1018 passed**.
- Preexistentes (comprobados sobre la base `a6ae261a`, no en `known_failures.txt`):
  `tests/integration/test_uuid_cutover_full_schema.py::test_full_schema_cut_is_referentially_sound`
  (`bi_branch_ranking: pk column 'id' not found`) y 2 de `tests/test_fase3_plan_cuentas.py`
  (`TestMigracion060…::test_unique_activo_periodo`, `test_insert_basico`: insertan sin `id`).
- `tests/architecture` por archivo (tope 600 s c/u): **182 de 273 archivos terminados, 0 failed, 0 error,
  0 XPASS** (10 con xfail de `known_failures.txt`; los 21+1 de Activos pasan). Se colgó
  `tests/architecture/test_no_schema_changes_outside_migrations.py` (no terminó; el `timeout` no lo cortó en Windows)
  y la corrida se detuvo ahí: **91 archivos sin correr** (de `test_no_schema_changes_outside_migrations.py` en
  adelante, orden alfabético). Pendiente: correrlos en CI.

## Decisiones a confirmar (2026-11-18, respondidas abajo)

- ASSET-004: en bases existentes, ¿borrar las tablas legacy VACÍAS (hecho así) es aceptable? Las que tengan filas se conservan.
- ASSET-006: «igual que Finanzas» se leyó como el patrón de la 333 (sólo `system_owner`/`admin`, sin roles de §82). ¿Se quieren además roles de §82 o gerente?
- ASSET-007: OWN y REGION no se emiten (REGION cae en BRANCH vía jerarquía del resolvedor común); ASSIGNED llega con ASSET-016.

## Decisiones del responsable 2026-11-20

1. **ASSET-004 — «Sí, elimina todo lo que sea legacy»** · `1c38559a`
   - m000 ya no crea las cinco tablas; la 060 se borró (disco, motor y su bloque de pruebas en
     `tests/test_fase3_plan_cuentas.py`, que eran 2 de las fallas preexistentes).
   - La 414 borra las seis; con filas falla con la lista y no borra nada.
   - Guardia nueva en `test_assets_guardrails_are_not_vacuous.py`: ninguna migración ni esquema las recrea.
   - Pruebas: `tests/integration/test_asset_legacy_tables_retired.py` (7; 3 fallaban); copia de la BD real: las seis se van.
   - No se tocó el andamiaje `asset_commands.py`/`asset_query_service.py`/`*_asset_use_case.py`: no usa estas tablas
     (sin SQL) y su borrado es SDLC-ASSET-003 (decisión «borrar», otro ítem).
2. **ASSET-006 — «A los roles» (crear los de §82) → BLOQUEADO.** `docs/sdlc/inputs/activos.md` §82 sólo lista 11
   nombres (`ASSET_VIEWER`, `ASSET_OPERATOR`, `ASSET_CUSTODIAN`, `ASSET_TECHNICIAN`, `ASSET_MAINTENANCE_SUPERVISOR`,
   `ASSET_MANAGER`, `ASSET_PHYSICAL_AUDITOR`, `ASSET_DISPOSAL_APPROVER`, `ASSET_DATA_STEWARD`, `ASSET_AUDITOR`,
   `ASSET_ADMINISTRATOR`) y «los roles agrupan permisos»; no fija qué `ACTIVOS.*` lleva cada uno ni su alcance.
   **Pregunta:** ¿qué permisos (de los 83 de `backend/application/assets/permissions.py`) y qué alcance
   (`ver.propios` / `ver.sucursal` / `ver.empresa`) lleva cada uno de los 11 roles? Sin código ni migración
   (416–418 sin usar). La 415 sigue sembrando todo en `system_owner`/`admin`.
3. **ASSET-007 — «Aplica todo» (OWN y REGION)** · `969af106`
   - Con el permiso pedido: `ver.empresa` o rol de toda la empresa → COMPANY; `ver.sucursal` → BRANCH, o REGION si
     una asignación vigente (`user_role_assignments`) cae sobre una unidad `REGION` de `org_units`; `ver.propios` →
     OWN por `custodian_user_id` del activo (también OT, garantías y bajas vía su activo); ninguno → nada.
   - ASSIGNED no se emite: no hay modelo de asignación de OT (llega con SDLC-ASSET-016).
   - Pruebas: `tests/unit/assets/test_asset_scope_levels.py` (13; 10 fallaban) y
     `tests/integration/test_asset_scope_resolver.py` (5, esquema real con 351/353: región y custodio).
   - Cambio de comportamiento: `ACTIVOS.ver` sin `ver.propios`/`ver.sucursal`/`ver.empresa` ya no da sucursal (fallo
     cerrado). Hoy sólo `system_owner`/`admin` tienen ACTIVOS y su comodín los deja en COMPANY.
   - Límite conocido: los permisos se evalúan sin sucursal (`permission_codes_for_user(uid, None)`): un permiso que
     sólo llegue por un rol asignado a una región no cuenta; el rol principal debe llevarlo.

### Resultados 2026-11-20 (worktree `lote-17b`)

- `tests/unit/assets` + 3 integraciones de Activos + `tests/test_fase3_plan_cuentas.py` + 23 guardias
  `tests/architecture/test_asset*.py` + `test_standalone_migrations_registered.py`: 341 passed, 2 skipped.
- `tests/unit/security tests/integration/security`: 352 passed.
- `tests/architecture/test_clean_birth_guardrails.py`: 37 passed, 1 xfail (conocido, SDLC-CORE-008), en dos tandas
  porque la primera agotó el tope de 580 s.
- La copia de la BD real con el motor oficial: sólo corren 414 y 415; las seis tablas legacy se van.

## Decisiones del responsable 2026-11-21

1. **ASSET-006 — «Sigue el estándar de permisos, misma lógica que Finanzas»** · `11202d43`, migración 416
   - Crea los 11 roles de §82 como roles de datos (nombre en minúsculas) y siembra sus `ACTIVOS.*`.
   - Igual que Finanzas: control separado de operación, segregación de §84 entre roles, todo para el administrador.
   - Prueba: `tests/integration/test_asset_roles_seed.py` (10; fallaban). Exige filas exactas en `rol_permisos`,
     un solo alcance por rol, viewer/auditor de sólo lectura y 8 pares de segregación. Copia de la BD real: ver tabla.

   | Rol | Alcance | Permisos (`ACTIVOS.`…) | # |
   |---|---|---|---|
   | asset_viewer | ver.sucursal | ver, ver.dashboard, ver.busqueda_global y los `*.ver` operativos (custodia, transferencia, mantenimiento, orden, inspección, inventario físico, documento, garantía, seguro, baja, etiqueta); sin costos | 15 |
   | asset_operator | ver.sucursal | viewer + crear, editar, comisionar, condicion.cambiar, custodia.asignar/reasignar/devolver/historial, prestamo.crear/devolver, transferencia.solicitar/preparar/enviar/cancelar, mantenimiento.orden.crear, documento.subir/descargar, etiqueta.crear/imprimir, baja.solicitar/cancelar | 36 |
   | asset_custodian | ver.propios | ver, ver.dashboard, custodia.ver/historial/devolver, prestamo.devolver, documento.ver, garantia.ver, etiqueta.ver | 10 |
   | asset_technician | ver.sucursal | mantenimiento.ver/plan.ver/orden.ver, orden.iniciar/pausar/completar, inspeccion.ver/ejecutar, condicion.cambiar, documento.ver/subir, etiqueta.ver | 15 |
   | asset_maintenance_supervisor | ver.sucursal | plan.crear/editar, orden.aprobar/asignar/cerrar/cancelar, costo de mantenimiento ver/editar, inspeccion.crear/aprobar/anular (no crea ni completa órdenes) | 19 |
   | asset_manager | ver.sucursal | viewer + editar(.sensible), suspender, reactivar, transferencia.aprobar/recibir/rechazar, costo/proyección, capitalizacion.*, inventario_fisico.crear/completar, diferencia.ver/resolver, baja.revisar/ejecutar, garantía/seguro gestionar, configuracion.ver/editar | 40 |
   | asset_physical_auditor | ver.sucursal | inventario_fisico.ver/contar, diferencia.ver, custodia.ver, etiqueta.ver | 8 |
   | asset_disposal_approver | ver.empresa | baja.ver/aprobar/rechazar, costo.ver, documento.ver | 8 |
   | asset_data_steward | ver.empresa | editar(.sensible), configuracion.ver/editar, etiqueta.ver/crear/reemplazar, documento.ver/subir, busqueda_global | 13 |
   | asset_auditor | ver.empresa | todo `*.ver` e `*.historial`, incluida ver.auditoria; nada de escritura | 24 |
   | asset_administrator | ver.empresa | los 83 | 83 |

   Segregación entre roles: solicitar ≠ aprobar ≠ ejecutar una baja; contar ≠ resolver diferencias; solicitar ≠
   aprobar/recibir una transferencia; completar orden ≠ enviar capitalización; crear orden ≠ aprobarla; ejecutar ≠
   aprobar una inspección. El administrador queda exento, como `admin`. Ningún rol asienta ni paga (§77).
2. **ASSET-007 — un permiso que llega sólo por un rol asignado a una región no cuenta; debe estar en el rol principal
   → «Sí».** Sin código: es el comportamiento implementado en `969af106`.

### Resultados 2026-11-22 (worktree `lote-17c`)

- Activos (unit, 4 integraciones, guardias `test_asset*`), `test_standalone_migrations_registered.py` y guardias
  `*permission*`/`*role*` de `tests/architecture`: 416 passed, 2 skipped, 2 xfailed (conocidos).
- `tests/unit/security tests/integration/security`: 352 passed.

### Decisiones a confirmar (vigentes)

- ASSET-006: la tabla rol → alcance → permisos de arriba es una deducción a partir de los nombres de §82 y de la
  lógica de Finanzas. En particular: aprobador de bajas y datos maestros con alcance de empresa; el gerente ejecuta
  las bajas aprobadas y configura el módulo; el técnico ve su sucursal hasta que exista ASSIGNED (SDLC-ASSET-016).
