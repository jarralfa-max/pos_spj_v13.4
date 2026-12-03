# SDLC-SEC-009 — Las sucursales asignadas a un usuario no tienen pantalla ni escritor

- **Prioridad:** P2
- **Nivel de riesgo:** T1
- **Origen:** build de SDLC-SYNC-006 (desviación DV6), 2026-12-02.
- **Estado:** borrador (2026-12-02)
- **Depende de:** —

## Problema
`usuarios_sucursales` decide qué sucursales alcanza un usuario además de la propia (Transferencias, Caja, Inventario), pero ningún código de `backend/` o `frontend/` la escribe. Sólo se puede cambiar editando la base a mano, y por eso tampoco hay un cambio que publicar al central (SDLC-SYNC-006 la replica leyéndola en el inventario inicial y en la foto del usuario).

## Evidencia
Rutas medidas en la rama `sdlc/sdlc-sync-006`.

- `pos_spj_v13.4/backend/infrastructure/db/repositories/security/permission_repository.py:122-123`: lectura `assigned_branch_ids`.
- `pos_spj_v13.4/backend/application/security/branch_scope_query_service.py:18`, `access_scope.py:7`, `session_branch_scope.py:4`: consumidores.
- `grep -rn "usuarios_sucursales" backend frontend`: ninguna escritura.

## Impacto
Un administrador no puede asignar ni quitar sucursales a un usuario desde la aplicación; las decisiones de alcance por sucursal del 2026-09-17 dependen de esta tabla.

## Objetivo
- Caso de uso para asignar y quitar sucursales a un usuario, con permiso `USUARIOS.<accion>` y auditoría.
- Sección en el expediente del usuario (Configuración → Usuarios), sin repetir pantallas existentes.
- El guardado publica la foto del usuario por `SecurityChangePublisher`.

## Alcance
- **Incluye:** caso de uso, repositorio, UI y prueba de que el cambio llega a `security_outbox`.
- **No incluye:** cambiar las reglas de alcance; `user_role_assignments` (ya tiene escritor).

## Restricciones
`CLAUDE.md`; UUIDv7 con `backend/shared/ids.py`; sin SQL en la UI; permisos `MODULO.accion`.

## Trabajo previo relacionado
SDLC-SYNC-006 (`sdlc/sdlc-sync-006`, `docs/sdlc/items/SDLC-SYNC-006/build-report.md`).

## Preguntas abiertas
- Ninguna.
