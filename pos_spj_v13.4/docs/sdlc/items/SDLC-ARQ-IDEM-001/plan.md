# SDLC-ARQ-IDEM-001 — Plan de implementación

- **Spec:** `items/SDLC-ARQ-IDEM-001/spec.md` (aprobado por autopiloto el 2026-11-02)
- **Rama:** `sdlc/sdlc-arq-idem-001` desde `claude/erp-financial-bounded-context-uqxz6b` @ `1c4786a7`
- **Estado:** aprobado por autopiloto (2026-11-02) — pendiente de revisión humana en el PR

## Línea base

Ejecutada el 2026-11-04 sobre `1c4786a7` (Python 3.13.12, pytest 9.1.1, `QT_QPA_PLATFORM=offscreen`, `TMP/TEMP` en `D:\spj_tmp\idem-001`, `-p no:cacheprovider`), desde `pos_spj_v13.4/`.

**Segmento de Ventas/POS** (784 pruebas recolectadas):

```
python -m pytest tests/unit/test_pos_checkout_dialogs.py tests/unit/test_sales_*.py tests/integration/sales \
  tests/integration/customer_display tests/integration/document_output/test_sales_print_job_client.py \
  tests/integration/document_output/test_sales_reprint_marketing_loyalty_cutover.py \
  tests/integration/document_output/test_sales_reprint_print_job_cutover.py \
  tests/integration/shell/test_sales_pos_module_migration.py tests/integration/test_orders_delivery_sales_finance_use_cases.py \
  tests/integration/test_pricing_channels_validity_minimum.py tests/integration/test_reverse_reconstruction_from_cutting_scheme.py \
  tests/integration/test_sales_checkout_settles_everything.py tests/integration/test_sales_pos_checkout_end_to_end.py \
  tests/integration/test_sales_pos_customer_search.py tests/integration/test_sales_pos_effective_pricing.py \
  tests/integration/test_sales_pos_reverse_reconstruction.py tests/ui/test_operations_standard_dialogs.py -v
```

- Fuera de `tests/ui`: **705 pasan, 7 fallan** (todas preexistentes):
  - `tests/unit/test_pos_checkout_dialogs.py::test_reintentar_el_cobro_no_duplica_pagos` — `module 'PyQt5.QtWidgets' has no attribute 'MessageDialog'` (ya en `docs/sdlc/baseline/2026-10-28.md:35`, ítem SDLC-CORE-010).
  - `tests/unit/test_sales_pos_visual_validation.py::TestResolutionValidation::test_checkout_width_is_identical_at_both_resolutions`
  - `tests/integration/test_pricing_channels_validity_minimum.py::{test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado, test_bajo_el_minimo_sin_motivo_no_se_autoriza, test_un_autorizador_sin_el_permiso_no_autoriza}`
  - `tests/integration/test_sales_checkout_settles_everything.py::{test_con_autorizacion_y_motivo_se_cobra_y_queda_negativo_y_auditado, test_la_autorizacion_sin_existencia_se_valida[sin_permiso]}`
- `tests/ui/test_operations_standard_dialogs.py`: 8 pasan; `test_payment_enter_adds_local_line_and_cancel_never_starts_checkout` falla (`StopIteration`: busca un botón «Cancelar» que hoy se llama «Cerrar», `payment_dialog.py:132`); `test_payment_retry_keeps_recorded_lines_and_accepts_once` **mata el proceso de pytest** (código 127, sin traza, también ejecutada sola), por lo que el resto del archivo no corre. Preexistente.
- Reproducción del defecto (paso 1, `--runxfail`): `assert [('CARD', 100), ('CARD', 100)] == [('CARD', 100)]` — el mismo `operation_id` deja dos pagos.

**Arquitectura** (`python -m pytest tests/architecture -q`): se ejecuta sobre una copia limpia de `1c4786a7` extraída con `git archive` a `D:\spj_tmp\idem-001\base` (la primera corrida en el worktree no avanzó del 15 % mientras corrían otras suites). Resultado: ver la sección «Línea base de arquitectura» al final (se agrega al terminar). Referencia previa: 22 fallas en `docs/sdlc/baseline/2026-10-28.md`.

## Pasos

| # | Archivo(s) | Cambio | Verificación del paso |
|---|---|---|---|
| 1 | `tests/integration/sales/test_sales_payment_idempotency.py` (nuevo) | Regresión T0: mismo `operation_id` enviado dos veces por el manejador cableado del POS → hoy dos pagos; y venta completa con tarjeta repetida + efectivo + cobro → caja/asiento. Marcadas `xfail(strict=True, raises=AssertionError)`. | `pytest <archivo>` → 2 xfailed; con `--runxfail` el fallo es el doble pago. |
| 2 | `backend/infrastructure/db/schema/sales_schema.py`, `migrations/standalone/356_sale_payment_operation_id.py` (nuevo), `migrations/engine.py`, `migrations/MIGRATION_LOG.md`, `tests/integration/sales/test_migration_356_sale_payment_operation_id.py` (nuevo) | Columna `operation_id` en `sale_payments` y `sale_payment_voids` (DDL + actualización idempotente), índices únicos parciales; migración 356 registrada y documentada. | Pruebas nuevas de CA6/CA7 sobre bases temporales; `tests/unit/test_sales_schema.py` sigue verde. |
| 3 | `backend/domain/sales/value_objects/sale_payment.py`, `backend/domain/sales/entities.py`, `backend/infrastructure/db/repositories/sales/sale_repository.py`, `tests/unit/test_sales_payment_idempotency.py` (nuevo) | `operation_id` en `SalePayment`/`SalePaymentVoid`, `Sale.record_payment(operation_id=…)`; repositorio lo persiste/hidrata y expone `find_payment_by_operation_id`. | Pruebas unitarias del repositorio (ida y vuelta, búsqueda en pagos y anulaciones); `tests/unit/test_sales_repository.py`, `test_sales_payment.py`, `test_sales_domain.py` verdes. |
| 4 | `backend/application/sales/use_cases/payment_use_cases.py`, `tests/integration/sales/test_sales_payment_idempotency.py`, `tests/unit/test_sales_payment_idempotency.py` | Replay / conflicto / anulado antes de crédito, vale y mixto; se quitan los `xfail` del paso 1; pruebas CA1, CA3, CA4, CA5. | Archivo del paso 1 pasa sin `xfail`; pruebas nuevas verdes; `tests/unit/test_sales_payment.py`, `tests/integration/test_orders_delivery_sales_finance_use_cases.py` verdes. |
| 5 | `frontend/desktop/modules/sales_pos/sales_pos_presenter.py`, `frontend/desktop/modules/sales_pos/dialogs/payment_dialog.py`, `tests/unit/test_pos_payment_operation_ids.py` (nuevo), dobles en `tests/unit/test_pos_checkout_dialogs.py` y `tests/ui/test_operations_standard_dialogs.py` | `new_operation_id()` y `operation_id` opcional en `open_sale`/`start_sale`/`begin_checkout`/`record_payment`; el diálogo guarda un id por línea local y uno de «iniciar cobro», reutilizados en cada «Confirmar». Los presentadores falsos ganan `new_operation_id`; la aserción de kwargs exactos incluye el id. | Pruebas CA8/CA9 verdes (QApplication en fixture de módulo); `tests/unit/test_sales_pos_presenter.py`, `test_pos_checkout_dialogs.py` sin fallas nuevas. |
| 6 | `docs/sdlc/items/SDLC-ARQ-IDEM-001/test-report.md` | Segmentos y comparación con la línea base. | Etapa Test. |

## Archivos que NO se tocan

- `docs/sdlc/BACKLOG.md` y artefactos de otros ítems (restricción del autopiloto).
- `backend/application/sales/use_cases/checkout_use_cases.py` y el `operation_id` de `checkout_sale`: replay del cobro es SDLC-ARQ-IDEM-002.
- `SaleRepository.save` borrar/reinsertar hijos y control de versión: SDLC-ARQ-IDEM-003/004.
- La causa del fallo de `test_reintentar_el_cobro_no_duplica_pagos` (parche a `QtWidgets.MessageDialog`) y de las dos pruebas de `tests/ui` rotas: SDLC-CORE-010 / pipeline UI; sólo se agrega `new_operation_id` a sus dobles.
- Shims intencionales de CLAUDE.md (finance/whatsapp), `migrations/pg/*` (el central no replica el id del pago).

## Migraciones

- `356_sale_payment_operation_id.py`: sin `sales` no hace nada; con `sales` llama `create_sales_schema(conn)` (patrón 288/341) y confirma. Prueba sobre bases SQLite creadas en `tmp_path` (fixture de pytest con `--basetemp` en `D:`), nunca un `.db` real: esquema anterior construido con el DDL actual sin la columna + pagos existentes → 356 dos veces → columnas, índices y pagos conservados con `NULL`.
- Reversa: `DROP INDEX ux_sale_payments_operation_id`, `DROP INDEX ux_sale_payment_voids_operation_id`, `ALTER TABLE sale_payments DROP COLUMN operation_id`, `ALTER TABLE sale_payment_voids DROP COLUMN operation_id` (SQLite ≥ 3.35) junto con revertir el código de este ítem.

## Criterio de terminado

| CA | Prueba |
|---|---|
| CA1 | `tests/integration/sales/test_sales_payment_idempotency.py::test_el_mismo_operation_id_registra_un_solo_pago` + `tests/unit/test_sales_payment_idempotency.py` (evento único) |
| CA2 | `tests/integration/sales/test_sales_payment_idempotency.py::test_pago_repetido_y_cobro_dejan_un_movimiento_de_caja_y_un_asiento` |
| CA3 | `tests/unit/test_sales_payment_idempotency.py` (otro monto / método / venta) |
| CA4 | `tests/unit/test_sales_payment_idempotency.py` (pago anulado) |
| CA5 | `tests/unit/test_sales_payment_idempotency.py` (vale no se aparta dos veces) |
| CA6 | `tests/integration/sales/test_migration_356_sale_payment_operation_id.py` (índice único parcial) |
| CA7 | `tests/integration/sales/test_migration_356_sale_payment_operation_id.py` (migración sobre base temporal + registro en `engine.py`) |
| CA8 | `tests/unit/test_pos_payment_operation_ids.py` (presentador) |
| CA9 | `tests/unit/test_pos_payment_operation_ids.py` (diálogo) |
| CA10 | Paso 1 (commit con `xfail` estricto) |
