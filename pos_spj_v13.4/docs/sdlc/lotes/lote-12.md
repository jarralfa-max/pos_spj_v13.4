# Lote 12 — Ventas y precios

Rama `fix/lote-12`, desde `claude/erp-financial-bounded-context-uqxz6b` en `a6ae261a`.

| Ítem | Estado | Commit(s) |
|------|--------|-----------|
| SDLC-ARQ-IDEM-001 | LISTO | 8 cherry-picks de `sdlc/sdlc-arq-idem-001` + `0e721894` |
| SDLC-SALES-001 | LISTO | `daace627` |
| SDLC-ARQ-IDEM-002 | LISTO | `6e25f615` |
| SDLC-ARQ-IDEM-003 | LISTO | `98a22bdc` |
| SDLC-ARQ-IDEM-004 | LISTO | `0b8ecaa2` |
| SDLC-CRED-001 | LISTO | `41cbe5dd` |

## Por ítem

### SDLC-ARQ-IDEM-001 — un intento de pago, un pago (LISTO)
- Cherry-pick en orden de `0a11b708`, `b113bbf4`, `38d64934`, `ba8aa41a`, `1623fa13`, `fbd1f01d`, `8b6aeb94`, `ed0519ce`.
- Conflictos resueltos conservando los dos lados: `sales_schema.py` (índice de referencia de SDLC-PAY-002 + `_upgrade_columns` de la 356), `engine.py` (356 entre 354 y 357), `MIGRATION_LOG.md` (sección 356 antes de la 358), `sale_repository.py` (INSERT con `operation_id` dentro del `try` que traduce el índice de referencia de PAY-002), `payment_use_cases.py` (la repetición se reconoce ANTES de revisar la referencia: un reintento no choca con la referencia de su propio pago original).
- `0e721894`: las pruebas de idempotencia capturan una referencia por intento en los métodos que la exigen desde PAY-002; el doble del presentador agrega `payment_reference_problem`.
- Pruebas: `tests/unit/test_sales_payment_idempotency.py`, `tests/unit/test_pos_payment_operation_ids.py`, `tests/integration/sales/test_sales_payment_idempotency.py`, `tests/integration/sales/test_migration_356_sale_payment_operation_id.py`.

### SDLC-SALES-001 — falla del motor de precios (LISTO)
- `resolve_sale_price` distingue "sin precio configurado" (None → catálogo, como hoy) de "Precios falló" (`PricingEngineFailedError`, código `PRICING_ENGINE_FAILED`).
- `AddSaleLineUseCase`: sin autorización la línea no se agrega; con otro usuario con `POS.precio.sobrescribir` + motivo entra al precio de catálogo marcada `CATALOG_AUTHORIZED`, con quién y por qué en el snapshot y en `SALE_LINE_ADDED` (decisión 2026-11-02: "con autorización").
- Cambiar cantidad o cliente con el motor caído falla sin tocar la venta. La vista previa no lanza.
- POS: clic, peso y escáner piden la autorización (`StockAuthorizationDialog` reutilizado); la composición inyecta `AuthorizerPermissionChecker` en `add_line`.
- Pruebas: `tests/unit/test_sales001_pricing_engine_failure.py` (11; 9 fallaban antes), `tests/unit/test_core012_sale_price_characterization.py` (las 2 marcadas `CAMBIA: SDLC-SALES-001` actualizadas), 3 nuevas en `tests/integration/sales/test_sales_pos_screen_flows.py` (la del cableado falla sin el cambio de `composition.py`).

### SDLC-ARQ-IDEM-002 — replay de operaciones ya aplicadas (LISTO)
- Migración **400** `sales_processed_operations` (patrón de `cash_processed_operations`).
- Checkout, devolución de línea y reverso escriben su `operation_id` en la misma transacción que su efecto; repetirlo devuelve el resultado guardado (`replayed=True`) sin otro folio, caja, inventario ni evento. Misma clave con otra venta u otros datos → `IDEMPOTENCY_CONFLICT`.
- El diálogo de cobro conserva la clave del cobro entre reintentos (también tras la autorización sin existencia).
- Caja ya tenía replay en apertura (SHIFT-004), movimientos y Corte Z: no se tocó.
- Medido antes: el 2.º checkout daba `INVALID_STATE`; una devolución repetida con cantidad pendiente se registraba DOS veces.
- Pruebas: `tests/unit/test_sales_operation_replay.py`, `tests/integration/sales/test_migration_400_sales_processed_operations.py`, `tests/unit/test_pos_payment_operation_ids.py::test_a_checkout_retry_resends_the_same_operation_id`.
- No hecho: la prueba de aceptación §15 T8 con reinicio de proceso real.

### SDLC-ARQ-IDEM-003 — hijos por diferencia y sólo-agregar (LISTO)
- `SaleRepository.save` guarda los hijos por diferencia: sólo sale lo que el agregado ya no tiene (línea quitada del carrito, pago anulado —registrado antes en `sale_payment_voids`—, cupón retirado, factura); las devoluciones nunca.
- Migración **401**: disparadores que rechazan UPDATE/DELETE en `sale_returns` y `cash_ledger_entries`; índice `ux_payment_records_sale` (con duplicados históricos protege desde el último y avisa en el log, criterio de la 384).
- `reverse_sale_cash` marca `payment_records` REVERSED, también en ventas sin efectivo.
- Prueba: `tests/integration/sales/test_idem003_append_only_children.py` (11; 3 fallaban antes).

### SDLC-ARQ-IDEM-004 — bloqueo optimista de ventas (LISTO)
- `SaleRepository` recuerda la versión con la que leyó cada venta; el upsert sólo actualiza si `sales.version` sigue igual, si no `SaleConcurrentModificationError` (`CONCURRENT_MODIFICATION`). Todo `execute` de los casos de uso de Ventas la convierte en un `SaleResult` de fallo.
- Una venta nueva, o guardada con un repositorio que no la leyó, conserva el upsert sin comparar.
- Prueba con dos conexiones: `tests/integration/sales/test_idem004_sale_optimistic_lock.py`.
- Nota: dentro de una UoW, SQLite ya serializa (el `SHARED` del lector bloquea el commit del otro); el conflicto aplica a lecturas fuera de transacción y al central.

### SDLC-CRED-001 — una sola fuente de saldo de crédito (LISTO)
- `CustomerAccountsReceivableSummaryQuery` ya no lee `cuentas_por_cobrar`; la única fuente es `receivables`.
- Sin migración de saldos: decisión del responsable 2026-11-02 ("no hay nada, se puede borrar; estamos en desarrollo"). La tabla legacy no se borró.
- Pruebas: `tests/integration/sales/test_sales_credit_exposure.py` (2 reescritas, fallaban antes del cambio), y adaptadas a la regla nueva `test_audit_d9f2bca_credit.py` (F02), `test_crm_21_read_path_wiring.py`, `test_customer_credit_application.py`, `test_crm_37_receivables_navigation.py`.

## Migraciones
- **356** `sale_payment_operation_id` (IDEM-001, cherry-pick).
- **400** `sales_processed_operations` (IDEM-002).
- **401** `sales_cash_append_only` (IDEM-003).
- Las tres registradas en `migrations/engine.py` en orden numérico y en `MIGRATION_LOG.md`; probadas sólo sobre bases en el directorio temporal de pytest. Sin carril PostgreSQL.

## Pruebas por ítem (corridas en esta rama)
- Ventas + POS + cobro + Caja + Pedidos + Fidelidad tras IDEM-004: 1389 passed, 4 xfailed.
- Ventas + POS + Precios tras SALES-001: 958 passed, 6 failed (preexistentes, abajo).
- Crédito (CRED-001): 66 passed en los módulos tocados.

## Pruebas finales
(se completan al terminar la corrida final)

## Fallos preexistentes
- 6 de autorizador en Precios: `tests/integration/pricing/test_pricing_write_layer.py` (`test_el_autorizador_se_valida_contra_rol_permisos`, `test_un_autorizador_sin_el_permiso_de_excepcion_no_autoriza`, `test_el_comodin_de_modulo_autoriza`) y `tests/integration/test_pricing_channels_validity_minimum.py` (`test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado`, `test_bajo_el_minimo_sin_motivo_no_se_autoriza`, `test_un_autorizador_sin_el_permiso_no_autoriza`): `no such column: sucursal_id` en fixtures reducidos (causa SDLC-CORE-011; las 3 primeras ya las lista `lote-7.md`). El lote no toca el verificador del autorizador.
- `tests/ui/test_operations_standard_dialogs.py::test_payment_enter_adds_local_line_and_cancel_never_starts_checkout` (busca «Cancelar», el botón se llama «Cerrar») y `::test_payment_retry_keeps_recorded_lines_and_accepts_once` (el proceso muere, 0xC0000409): fallan igual con los archivos de la base `a6ae261a`.
- `tests/test_credit_flow_refactor.py` y `tests/test_finance_remaining_fixes.py`: 43 failed también con la consulta de la base (raíz `tests/` con fallas conocidas).

## Decisiones a confirmar
1. SALES-001: el "gerente" que autoriza el precio de catálogo es quien tenga `POS.precio.sobrescribir` (la 268 lo siembra a gerente/admin/system_owner).
2. SALES-001: con el motor de precios caído, cambiar cantidad o cliente se rechaza (no conserva el precio anterior en silencio).
3. SALES-001: "precio bajo el mínimo exige autorización" al AGREGAR una línea NO se implementó (hoy se exige sólo en descuentos); no hay regla escrita para el alta de línea. ¿Debe pedirse también ahí?
4. IDEM-003: el corte de caja sigue contando los cobros electrónicos de una venta reversada (lee CONFIRMED y REVERSED) para no cambiar cifras sin decisión. ¿Debe excluirlos?
5. CRED-001: la tabla `cuentas_por_cobrar` se dejó de leer pero no se borró. ¿Se elimina en una migración?
