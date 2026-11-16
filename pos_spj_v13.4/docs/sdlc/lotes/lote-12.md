# Lote 12 — Ventas y precios (rama `fix/lote-12`, base `a6ae261a`)

Estado en curso (se completa al cerrar el lote).

- **SDLC-ARQ-IDEM-001 — LISTO.** Cherry-pick de los 8 commits de `sdlc/sdlc-arq-idem-001` + `0e721894` (integración con SDLC-PAY-002: la repetición se reconoce antes de revisar la referencia). Migración 356 registrada entre 354 y 357. Pruebas: `tests/unit/test_sales_payment_idempotency.py`, `tests/unit/test_pos_payment_operation_ids.py`, `tests/integration/sales/test_sales_payment_idempotency.py`, `tests/integration/sales/test_migration_356_sale_payment_operation_id.py`.
- **SDLC-SALES-001 — LISTO (pendiente suite amplia).** `daace627`. Falla del motor ≠ sin precio; catálogo sólo con autorización `POS.precio.sobrescribir` + motivo. Pruebas: `tests/unit/test_sales001_pricing_engine_failure.py`, `tests/unit/test_core012_sale_price_characterization.py`, 3 pruebas nuevas en `tests/integration/sales/test_sales_pos_screen_flows.py`.
- En curso: revisar 6 fallas de autorizador en `tests/integration/pricing/test_pricing_write_layer.py` y `tests/integration/test_pricing_channels_validity_minimum.py` (por confirmar si son previas).
- Falta: SDLC-ARQ-IDEM-002, SDLC-ARQ-IDEM-003, SDLC-ARQ-IDEM-004, SDLC-CRED-001; corrida final de `tests/architecture`.
- Decisiones a confirmar: (1) el permiso del "gerente" que autoriza el catálogo es `POS.precio.sobrescribir` (sembrado a gerente/admin/system_owner por la 268); (2) con el motor caído, cambiar cantidad o cliente se rechaza (no conserva el precio viejo); (3) el precio bajo el mínimo al AGREGAR línea no se tocó — hoy sólo se exige en descuentos.
- Pruebas UI preexistentes: `tests/ui/test_operations_standard_dialogs.py::test_payment_enter_adds_local_line_and_cancel_never_starts_checkout` (botón «Cancelar» ya se llama «Cerrar») y `::test_payment_retry_keeps_recorded_lines_and_accepts_once` (el proceso muere, código 0xC0000409) fallan igual con los archivos de la base `a6ae261a`.
