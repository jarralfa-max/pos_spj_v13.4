# Lote 17 — Activos (rama `fix/lote-17`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-18.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ASSET-001 | DESCARTADO (decisión) | — |
| SDLC-ASSET-002 | LISTO | `c99c50ac` |
| SDLC-ASSET-004 | pendiente | — |
| SDLC-ASSET-005 | pendiente | — |
| SDLC-ASSET-006 | pendiente | — |
| SDLC-ASSET-007 | pendiente | — |

## SDLC-ASSET-001 — DESCARTADO por decisión
Respuesta del responsable: «construir la capa de escritura» (no ocultar). El módulo sigue visible
(`migrated_modules_navigation.py:216-219`); la construcción es SDLC-ASSET-010/011/012, fuera de este ítem. Sin cambio de código.

## SDLC-ASSET-002 — LISTO
Raíces pendientes declaradas (infra/esquema → ASSET-010), andamiaje con ruta correcta y escaneado,
guardia de tablas legacy, rutas (36 + permiso + capacidad), Design System real, Decimal con lista de baja
(`asset_commands.py`: 2 float → ASSET-003) y xfail estricto de alcance → ASSET-007.
Prueba: `tests/architecture/test_assets_guardrails_are_not_vacuous.py` (fallaba al importar: no existían
`PENDING_ASSET_ROOTS`/`LEGACY_ASSET_TABLES`; la lista de andamiaje apuntaba a rutas inexistentes).

## Migraciones

(ninguna aún; rango asignado 414–418)

## Decisiones a confirmar

(ninguna aún)
