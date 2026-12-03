# SDLC-SYNC-007 — El central no guarda la historia del árbol de unidades organizacionales

- **Prioridad:** P2
- **Nivel de riesgo:** T1
- **Origen:** build de SDLC-SYNC-006 (desviación DV5 aprobada), 2026-12-02.
- **Estado:** borrador (2026-12-02)
- **Depende de:** SDLC-SYNC-006

## Problema
`central_org_units` guarda sólo el estado actual de cada unidad. La consulta central `has_permission(usuario, permiso, sucursal, instante)` de SDLC-SYNC-006 evalúa las asignaciones con ámbito `ORG_UNIT` contra el árbol de HOY, aunque pregunte por un instante pasado. Si una sucursal cambió de región, la respuesta histórica puede ser incorrecta.

## Evidencia
- `pos_spj_v13.4/migrations/pg/p005_central_org_units.py:17`: tabla sin columnas de vigencia ni versión.
- `pos_spj_v13.4/docs/sdlc/items/SDLC-SYNC-006/plan.md` (DV5) y `build-report.md`: limitación documentada.

## Impacto
Auditorías de permisos en un instante pasado (SDLC-ARQ-SYNC-003) pueden dar un resultado distinto al que regía entonces cuando el árbol cambió.

## Objetivo
- El central guarda versiones del árbol con vigencia (como `central_security_versions`).
- `has_permission` en un instante usa el árbol vigente en ese instante.

## Alcance
- **Incluye:** migración PG con versión del árbol, proyector y consulta.
- **No incluye:** cambiar cómo la estación administra unidades.

## Restricciones
`CLAUDE.md`; UUIDv7 con `backend/shared/ids.py`; sin SQL en la UI; permisos `MODULO.accion`.

## Trabajo previo relacionado
SDLC-SYNC-006 (`sdlc/sdlc-sync-006`, `docs/sdlc/items/SDLC-SYNC-006/build-report.md`).

## Preguntas abiertas
- Ninguna.
