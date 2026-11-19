# Lote 18 — Núcleo y configuración (rama `fix/lote-18`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-18.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-BI-002 | LISTO (suites en curso) | `f2e431ec` |
| SDLC-BI-003 | pendiente | — |
| SDLC-CORE-002 | pendiente | — |
| SDLC-CORE-003 | pendiente | — |
| SDLC-CORE-008 | pendiente | — |
| SDLC-CORE-010 | pendiente | — |

## Notas por ítem

(se completan al avanzar)

### SDLC-BI-002 — LISTO (falta correr suites del módulo)
- Seguía: `bi_settings_service.py:38-39` caía a memoria; `alert_explorer_presenter.py:91,98` `new_uuid()` por evaluación; 13 `except` devolvían `[]`/0.
- Hecho: `bi.*` al catálogo gobernado (lee `ConfigurationReader`, escribe `UpdateBiSettingsUseCase` → `GovernedSettingsWriter`, permiso `INTELIGENCIA_BI.configurar`); migración 419 (`analytical_alert_rules`, `analytical_alerts`, sync de catálogo); `AlertEvaluationService` pasa `existing_alerts` y guarda transiciones; las consultas lanzan `AnalyticsQueryError` (las páginas ya muestran la excepción).
- Se deja el `try` de `_stock_source` (elige fuente por bandera, no es dato).
- Prueba: `tests/integration/business_intelligence/test_bi_settings_alerts_and_query_errors.py` (7; en la base no colectaba: `UpdateBiSettingsUseCase`/`AnalyticsQueryError` no existían).
- A confirmar: no hay pantalla de BI para editar los parámetros (el caso de uso existe, ninguna UI lo llama).

## Líneas borradas de `tests/known_failures.txt`

## Migraciones

Rango asignado 419–421 (carril PG `p013`).

## Resultados de pruebas

## Preexistentes

## Decisiones a confirmar
