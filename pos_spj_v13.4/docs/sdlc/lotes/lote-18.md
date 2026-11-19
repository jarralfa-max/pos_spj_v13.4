# Lote 18 — Núcleo y configuración (rama `fix/lote-18`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-18.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-BI-002 | LISTO (suites en curso) | `f2e431ec` |
| SDLC-BI-003 | LISTO (suites en curso) | `c09af380` |
| SDLC-CORE-002 | LISTO parcial (suites en curso) | `77f15806` |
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

### SDLC-BI-003 — LISTO (falta correr suites del módulo)
- Seguía: `bi_forecast_query_service.py:34-40` promedio móvil propio en float.
- Hecho: serie `daily_revenue` (catálogo de series), `SqliteDailyRevenueReader` + `SqliteForecastingSeriesReader`; `DemandPlanningService.forecast_daily_revenue` (mismo modelo/backtest, model_key `revenue_planning_default`); `BiForecastQueryService` sólo adapta. Sin historial: `disponible=False` + motivo.
- Prueba: `tests/integration/business_intelligence/test_bi_single_forecast_engine.py` (3; fallaban las 3 en la base).
- A confirmar: (1) manda el motor de la página de Pronóstico (lo dice el objetivo del intent); (2) `bi.forecast_window_days` era la ventana del promedio móvil del tablero y es el horizonte por omisión de la página: el tablero ya no lo usa; (3) cada carga del tablero guarda una corrida en `forecast_runs`; (4) la plataforma rellena días sin venta con ceros imputados, así que una sucursal nueva recibe pronóstico aunque tenga 3 días de ventas.

### SDLC-CORE-002 — LISTO parcial (falta correr suites de los segmentos)
- Seguía: 42 sitios `f"{origen}:etiqueta"` en finanzas, ventas, inventario, pedidos e integraciones (más 4 lectores del mismo id).
- Hecho: todos pasan a `derived_uuidv7(origen, etiqueta)` (ya existente en `backend/shared/ids.py`); lector y escritor de cada id usan la misma derivación (p. ej. `adjustment_use_cases.py` `:in/:out`). Sin lectura dual (no hay datos: decisión PAY-002/CRED-001).
- Prueba: `tests/architecture/test_derived_operation_ids_are_uuids.py` (fallaba con 41 sitios).
- Falta: validación en la columna/contrato (`inventory_ledger.operation_id`, `InventoryMovement.create`): ~50 fixtures de pruebas usan ids como `"seed"`/`"op-1"`; queda pendiente. Fuera de alcance: CRM/clientes (`automation_use_cases.py`, `convert_lead_use_case.py`…), no son dinero ni inventario.

## Líneas borradas de `tests/known_failures.txt`

## Migraciones

Rango asignado 419–421 (carril PG `p013`).

## Resultados de pruebas

## Preexistentes

## Decisiones a confirmar
