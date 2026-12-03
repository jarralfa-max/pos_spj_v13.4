# SDLC-SEC-010 — Configuración arma los servicios de usuarios y roles sin publicador de seguridad

- **Prioridad:** P2
- **Nivel de riesgo:** T1
- **Origen:** build de SDLC-SYNC-006, 2026-12-02.
- **Estado:** borrador (2026-12-02)
- **Depende de:** SDLC-SYNC-006

## Problema
`workspace_query_service.py` construye `UserManagementService` y `RoleManagementService` sin `SecurityChangePublisher`. Hoy sólo los usa para leer, pero los servicios exponen métodos de escritura: si alguien guarda por esa vía, el cambio no se publica al central. La guardia `tests/architecture/test_security_writes_publish.py` no lo detecta porque el servicio sí puede publicar cuando se le pasa el publicador.

## Evidencia
- `pos_spj_v13.4/backend/application/queries/configuracion/workspace_query_service.py:837`: `UserManagementService(self._user_directory_repository())`.
- `pos_spj_v13.4/backend/application/queries/configuracion/workspace_query_service.py:842`: `RoleManagementService(self._user_directory_repository())`.

## Impacto
Riesgo latente: un cambio de usuario o rol hecho por esta vía no llegaría al central y el central negaría o concedería con datos viejos.

## Objetivo
- El servicio de consulta no recibe objetos con métodos de escritura (puerto sólo de lectura), o los recibe con publicador.
- Una guardia falla si se construye un servicio de escritura de seguridad sin publicador fuera de la raíz de composición.

## Alcance
- **Incluye:** el servicio de consulta y la guardia.
- **No incluye:** otros escritores (cubiertos por SDLC-SYNC-006).

## Restricciones
`CLAUDE.md`; UUIDv7 con `backend/shared/ids.py`; sin SQL en la UI; permisos `MODULO.accion`.

## Trabajo previo relacionado
SDLC-SYNC-006 (`sdlc/sdlc-sync-006`, `docs/sdlc/items/SDLC-SYNC-006/build-report.md`).

## Preguntas abiertas
- Ninguna.
