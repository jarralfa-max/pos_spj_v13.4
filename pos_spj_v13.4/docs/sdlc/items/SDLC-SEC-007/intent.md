# SDLC-SEC-007 — El central no valida el permiso del usuario que originó cada evento replicado

- **Prioridad:** P2
- **Nivel de riesgo:** T0
- **Origen:** decisión del responsable del 2026-12-01 sobre SDLC-SEC-003 (se divide: capacidades de estación ahora, permiso del usuario después)
- **Estado:** borrador (2026-12-01)
- **Depende de:** SDLC-SEC-003; Slice 7 de la arquitectura híbrida (usuarios y permisos replicados al central), que hoy no tiene ítem en el backlog

## Problema
El central acepta un evento si la estación que lo envía tiene la capacidad para ese tipo de hecho (SDLC-SEC-003). No comprueba que el usuario que hizo la operación tuviera permiso para hacerla. Dentro de lo que su estación tiene permitido, un usuario sin permiso puede generar eventos que el central acepta y proyecta.

## Evidencia
Rutas relativas a `pos_spj_v13.4/`, medidas en la rama `fix/integracion-ronda-3` (commit `4fa9042f`).

- `backend/application/sync/central_ingestion.py:91` — `StationCapabilityAuthorizer` valida la estación y el tipo de hecho; no consulta permisos de usuario.
- El central no tiene copia de usuarios, roles ni `rol_permisos`: la réplica de esos datos es el Slice 7, que no existe (bitácora `docs/sdlc/lotes/integracion-ronda-3.md`, SDLC-SEC-003). **No verificado** si algún evento lleva hoy el id del actor de forma uniforme.

## Impacto
Riesgo de seguridad acotado: un usuario sin permiso, en una estación autorizada, puede producir ventas, movimientos o asientos que el central da por buenos. La validación local del escritorio sigue aplicando, así que el hueco sólo se abre si se altera la estación.

## Objetivo
- Todo evento replicado lleva el usuario que lo originó.
- El central rechaza a cuarentena el evento cuyo usuario no tenía, en el momento de la operación, el permiso `MODULO.accion` correspondiente, y avisa al administrador.
- Los eventos derivados (asiento, inventario, puntos de una venta) se validan contra el permiso de la operación que los originó.

## Alcance
- **Incluye:** usuario en el sobre del evento, mapa tipo de hecho → permiso, validación y cuarentena en el central, pruebas.
- **No incluye:** la réplica de usuarios y permisos al central (Slice 7).

## Restricciones
`CLAUDE.md`; permisos del registro central `MODULO.accion`, nunca por nombre de rol; la cuarentena no borra eventos; migraciones del carril PostgreSQL probadas en el job `central-postgres`.

## Trabajo previo relacionado
SDLC-SEC-003 (capacidades por tipo de estación y cuarentena), SDLC-SYNC-002, memoria del pipeline híbrido (Slices 0–6 hechos).

## Preguntas abiertas
- El Slice 7 no tiene ítem en el backlog: ¿se crea uno para la réplica de usuarios y permisos al central?
- Si el usuario perdió el permiso entre la operación y la llegada del evento al central, ¿se valida contra el permiso vigente en el momento de la operación?
