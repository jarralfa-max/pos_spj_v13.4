# SDLC-SYNC-006 — El central no conoce usuarios, roles, permisos ni asignaciones de sucursal (Slice 7)

- **Prioridad:** P1
- **Nivel de riesgo:** T0
- **Origen:** decisión del responsable del 2026-12-02 (Slice 7 de la arquitectura híbrida; destraba SDLC-SEC-007)
- **Estado:** aprobado (2026-12-02, Alfred) — pasa por `/sdlc-design`, no por `/sdlc-corregir`
- **Depende de:** servidor central desplegado (decisión 2026-11-02 sobre SDLC-SYNC-005: «aún no»); SDLC-ARQ-PERM-001

## Problema
El central recibe y proyecta eventos de las estaciones, pero no tiene copia de los usuarios, roles, permisos ni asignaciones de sucursal. Por eso no puede saber quién envió cada evento ni si tenía permiso para hacerlo: sólo valida la capacidad de la estación (SDLC-SEC-003).

## Evidencia
Rutas relativas a `pos_spj_v13.4/`, medidas en la rama `fix/integracion-ronda-3`.

- `migrations/pg/p001…p007`: el esquema central crea `sync_inbox`, `sync_stations`, `sync_conflicts`, `sync_aggregate_heads`, `device_invitations`, `central_org_units`, `central_device_events`, `central_projection_log` y las proyecciones de ventas, inventario, caja, finanzas, crédito y lealtad. No hay tabla de usuarios, roles, permisos ni `usuarios_sucursales`.
- `backend/application/sync/central_ingestion.py:91` — `StationCapabilityAuthorizer` sólo consulta la estación.
- Bitácora `docs/sdlc/lotes/integracion-ronda-3.md` (SDLC-SEC-003): la validación del usuario quedó bloqueada por esta falta.

## Impacto
Seguridad: dentro de lo que su estación permite, un usuario sin permiso puede generar eventos que el central acepta. Mientras no exista este ítem, SDLC-SEC-007 no puede empezar.

## Objetivo
- El central tiene una réplica de usuarios, roles, permisos (`MODULO.accion`) y asignaciones de sucursal, con versión y fecha de vigencia, suficiente para responder «¿el usuario X tenía el permiso P en la sucursal S en el momento T?».
- La réplica viaja por el mismo canal firmado de sincronización (sobre de replicación, outbox único, bandeja del central), sin conexión directa a PostgreSQL desde el escritorio (SDLC-ARQ-HYB-004).
- Hay una regla explícita de quién manda sobre los usuarios cuando una estación lleva días sin conexión.

## Alcance
- **Incluye:** esquema central (carril `pg`), productores de los cambios de usuarios/roles/permisos/asignaciones, proyección en el central, consulta de permiso vigente en un instante, pruebas.
- **No incluye:** la validación de cada evento contra el permiso del usuario (SDLC-SEC-007); administrar usuarios desde el central.

## Restricciones
`CLAUDE.md`; UUIDv7 con `backend/shared/ids.py`; nunca replicar contraseñas ni hashes de contraseña sin decisión explícita; permisos del registro central `MODULO.accion`, nunca por nombre de rol; migraciones `pg` probadas en el job `central-postgres`; presupuesto $0.

## Trabajo previo relacionado
Pipeline híbrido (Slices 0–6), SDLC-SYNC-001…005, SDLC-SEC-003, SDLC-SEC-007, SDLC-ARQ-PERM-001, SDLC-ARQ-HYB-004.

## Preguntas abiertas (para el spec)
- ¿Quién manda sobre los usuarios cuando una estación lleva días sin conexión: la última versión que vio la estación, la del central o la más restrictiva de las dos? ¿Qué pasa con los eventos generados por un usuario dado de baja mientras la estación estaba sin conexión?
- ¿Dónde se administran los usuarios: sólo en las estaciones (y el central replica) o también en el central?
