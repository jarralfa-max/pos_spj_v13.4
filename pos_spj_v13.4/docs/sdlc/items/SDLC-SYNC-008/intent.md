# SDLC-SYNC-008 — Vigencia de asignaciones de rol: el central evalúa en UTC y la estación en hora local

- **Prioridad:** P2
- **Nivel de riesgo:** T1
- **Origen:** build de SDLC-SYNC-006, 2026-12-02.
- **Estado:** borrador (2026-12-02)
- **Depende de:** SDLC-SYNC-006

## Problema
`valid_from` y `valid_until` de `user_role_assignments` son fechas de calendario sin zona. La estación las compara con la fecha local de hoy y el central con la fecha UTC del instante consultado. Entre la medianoche local y la medianoche UTC (6 horas en el centro de México) las dos respuestas pueden diferir: el central dice que una asignación ya venció o aún no empieza y la estación dice lo contrario.

## Evidencia
- `pos_spj_v13.4/backend/infrastructure/central/security_permission_repository.py:125`: `dia = self._at.date()` sobre un instante UTC (`central_permission_query.py:55`).
- `pos_spj_v13.4/backend/application/security/access_scope.py:83-85`: `hoy = self._today()` local.
- `pos_spj_v13.4/backend/domain/organization/role_assignment.py:95-103`: `effective_on` compara fechas.

## Impacto
Respuestas de permiso distintas entre central y estación en la ventana de cambio de día; afecta auditorías y la futura validación central del permiso (SDLC-SEC-007).

## Objetivo
- Una sola regla: la fecha de vigencia se evalúa en la zona horaria de la sucursal (o una zona de la empresa), en ambos lados.
- Prueba en el borde de medianoche que da la misma respuesta en estación y central.

## Alcance
- **Incluye:** la regla de fecha en ambos lados y su prueba.
- **No incluye:** cambiar el tipo de las columnas.

## Preguntas abiertas
- ¿La zona es la de la sucursal donde se usa el permiso o una sola zona de la empresa?

## Restricciones
`CLAUDE.md`; UUIDv7 con `backend/shared/ids.py`; sin SQL en la UI; permisos `MODULO.accion`.

## Trabajo previo relacionado
SDLC-SYNC-006 (`sdlc/sdlc-sync-006`, `docs/sdlc/items/SDLC-SYNC-006/build-report.md`).
