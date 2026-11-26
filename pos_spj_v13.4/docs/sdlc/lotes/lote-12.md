# Lote 12 — Ventas y precios

Rama `fix/lote-12`, desde `claude/erp-financial-bounded-context-uqxz6b` en `a6ae261a`.

| Ítem | Estado | Commit(s) |
|------|--------|-----------|
| SDLC-ARQ-IDEM-001 | LISTO | 8 cherry-picks de `sdlc/sdlc-arq-idem-001` + `0e721894` |
| SDLC-SALES-001 | LISTO | `daace627`, `41fd1973` |
| SDLC-ARQ-IDEM-002 | LISTO | `6e25f615`, `b77e8e87`, `d7654cac`, `57f07a0d` |
| SDLC-ARQ-IDEM-003 | LISTO | `98a22bdc`, `e5257eb5` |
| SDLC-ARQ-IDEM-004 | LISTO | `0b8ecaa2` |
| SDLC-CRED-001 | LISTO | `41cbe5dd`, `04e668a0` |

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
- No hecho: el Objetivo pide además que el resultado de precio lleve origen, versión y mínimo, y que "bajo mínimo exija autorización registrada" al agregar la línea. Falta la regla de quién autoriza (decisión 3). El contrato de precio sigue entregando sólo el monto; el mínimo ya lo consulta el descuento por su propio puerto (`minimum_price`).
- Pruebas: `tests/unit/test_sales001_pricing_engine_failure.py` (11; 9 fallaban antes), `tests/unit/test_core012_sale_price_characterization.py` (las 2 marcadas `CAMBIA: SDLC-SALES-001` actualizadas), 3 nuevas en `tests/integration/sales/test_sales_pos_screen_flows.py` (la del cableado falla sin el cambio de `composition.py`).

### SDLC-ARQ-IDEM-002 — replay de operaciones ya aplicadas (LISTO)
- Migración **400** `sales_processed_operations` (patrón de `cash_processed_operations`).
- Checkout, devolución de línea y reverso escriben su `operation_id` en la misma transacción que su efecto; repetirlo devuelve el resultado guardado (`replayed=True`) sin otro folio, caja, inventario ni evento. Misma clave con otra venta u otros datos → `IDEMPOTENCY_CONFLICT`.
- El POS sólo reutiliza la clave si la respuesta se PERDIÓ (excepción): un fallo devuelto no se registró y el siguiente intento —incluido el autorizado sin existencia— lleva clave nueva (`d7654cac`). Devolución y reverso del POS llevan la clave de su intención hasta el backend (antes cada llamada generaba una nueva y el replay era inalcanzable).
- Un cobro repetido no vuelve a abrir el cajón (`b77e8e87`).
- Caja: suspender, reanudar y pre-cerrar repetidos devuelven lo ya aplicado vía `cash_audit_log` (`57f07a0d`; antes `CLOSING -> CLOSING`).
- Caja ya tenía replay en apertura (SHIFT-004), movimientos y Corte Z (el cierre final).
- Medido antes: el 2.º checkout daba `INVALID_STATE`; una devolución repetida con cantidad pendiente se registraba DOS veces.
- Pruebas: `tests/unit/test_sales_operation_replay.py`, `tests/integration/sales/test_migration_400_sales_processed_operations.py`, `tests/unit/test_pos_payment_operation_ids.py` (cobro, fallo devuelto, devolución y reverso), `tests/integration/cash_register/test_cash_shift_lifecycle.py::test_repeating_a_transition_with_its_operation_returns_the_original`.
- Un doble clic que llega DESPUÉS de una respuesta recibida es una intención nueva (devolver otra unidad sigue permitido); sólo la respuesta perdida se protege.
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
- **402** `drop_cuentas_por_cobrar` (CRED-001, decisión 2026-11-16).
- Las tres registradas en `migrations/engine.py` en orden numérico y en `MIGRATION_LOG.md`. Probadas sobre bases en el directorio temporal de pytest y con el motor completo desde cero sobre una base en el scratchpad (tabla, 4 disparadores, `ux_payment_records_sale` e índices de 356/384 presentes; 356/400/401 en `schema_migrations`). No se pudo abrir una copia de la base real desde este entorno (`unable to open database file` al leerla en modo sólo lectura). Sin carril PostgreSQL.

## Pruebas por ítem (corridas en esta rama)
- Ventas + POS + cobro + Caja + Pedidos + Fidelidad tras IDEM-004: 1389 passed, 4 xfailed.
- Ventas + POS + Precios tras SALES-001: 958 passed, 6 failed (preexistentes, abajo).
- Crédito (CRED-001): 66 passed en los módulos tocados.

## Pruebas finales
- `python -m compileall -q .`: rc 0, sin errores.
- `tests/architecture`: en un solo proceso la corrida murió en silencio hacia el 60 % (sin línea de resumen, patrón de caída del proceso Qt), así que se corrió **archivo por archivo** (273 archivos, un proceso cada uno): **los 273 con rc 0, 935 passed, 0 failed**; 1 XPASS de la lista de fallas conocidas (`test_whatsapp_runtime_imports.py::test_import_is_independent_of_desktop_and_does_not_change_python_path`, SDLC-WA-016). La caída del proceso único no se aisló: queda por confirmar si ya ocurría en la base.
- Áreas tocadas (customer_credit, crm43, customers, finance, `tests/unit/customer_credit`, sales, `test_sales_*`, `test_pos_*`, cash_register): **1696 passed, 2 xfailed, 0 failed** (antes de `d7654cac`/`57f07a0d`); después, `tests/integration/sales` + devoluciones + replay: 219 passed; Caja (`tests/integration/cash_register`, `tests/unit/cash_register`): 359 passed.
- Motor de migraciones completo desde cero sobre una base en el scratchpad: 356/400/401 aplicadas y sus objetos presentes.

## Fallos preexistentes
- 6 de autorizador en Precios: `tests/integration/pricing/test_pricing_write_layer.py` (`test_el_autorizador_se_valida_contra_rol_permisos`, `test_un_autorizador_sin_el_permiso_de_excepcion_no_autoriza`, `test_el_comodin_de_modulo_autoriza`) y `tests/integration/test_pricing_channels_validity_minimum.py` (`test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado`, `test_bajo_el_minimo_sin_motivo_no_se_autoriza`, `test_un_autorizador_sin_el_permiso_no_autoriza`): `no such column: sucursal_id` en fixtures reducidos (causa SDLC-CORE-011; las 3 primeras ya las lista `lote-7.md`). El lote no toca el verificador del autorizador.
- `tests/ui/test_operations_standard_dialogs.py::test_payment_enter_adds_local_line_and_cancel_never_starts_checkout` (busca «Cancelar», el botón se llama «Cerrar») y `::test_payment_retry_keeps_recorded_lines_and_accepts_once` (el proceso muere, 0xC0000409): fallan igual con los archivos de la base `a6ae261a`.
- `tests/test_credit_flow_refactor.py` y `tests/test_finance_remaining_fixes.py`: 43 failed también con la consulta de la base (raíz `tests/` con fallas conocidas).

## Decisiones a confirmar (respondidas el 2026-11-16, ver abajo)
1. SALES-001: el "gerente" que autoriza el precio de catálogo es quien tenga `POS.precio.sobrescribir` (la 268 lo siembra a gerente/admin/system_owner).
2. SALES-001: con el motor de precios caído, cambiar cantidad o cliente se rechaza (no conserva el precio anterior en silencio).
3. SALES-001 (pendiente del ítem): el Objetivo pide que un precio bajo el mínimo al AGREGAR una línea exija autorización registrada. ¿Con qué permiso se autoriza: `POS.descuento.sobrescribir` (el del descuento bajo mínimo) o `POS.precio.sobrescribir`?
4. IDEM-003: el corte de caja sigue contando los cobros electrónicos de una venta reversada (lee CONFIRMED y REVERSED) para no cambiar cifras sin decisión. ¿Debe excluirlos?
5. CRED-001: la tabla `cuentas_por_cobrar` se dejó de leer pero no se borró. ¿Se elimina en una migración?

## Decisiones del responsable 2026-11-16
1. Permiso para precio bajo el mínimo al agregar línea → «POS.precio.sobrescribir». Hecho en `41fd1973`: sin autorización `BELOW_MINIMUM` y no se agrega; con otro usuario y motivo entra con el mínimo, quién y por qué en snapshot y evento. Pruebas: `tests/unit/test_sales001_pricing_engine_failure.py` (5 nuevas fallaban antes), `tests/integration/sales/test_sales_pos_screen_flows.py::test_a_price_below_the_minimum_asks_for_authorization`.
2. ¿El corte excluye los cobros electrónicos de una venta reversada? → «Sí, los deja fuera». Hecho en `e5257eb5`: el desglose de X/Z excluye las asignaciones sin cajón de un `payment_records` REVERSED; el efectivo se queda (su reverso está en el ledger). El asiento del cierre (`cash_shift_closed_handler`) sólo usa efectivo esperado/contado/ventas en efectivo, así que sigue cuadrando (debe = haber): el esperado no cambia. Pruebas: `tests/integration/sales/test_idem003_append_only_children.py::test_the_cut_leaves_out_electronic_payments_of_a_reversed_sale` (fallaba antes) y `::test_the_cash_part_of_a_reversed_sale_stays_in_the_cut`.
3. ¿Se borra `cuentas_por_cobrar` con una migración? → «Sí, no contiene datos». Hecho en `04e668a0`: migración **402** `drop_cuentas_por_cobrar`, registrada en `engine.py` y `MIGRATION_LOG.md`. Se niega (RuntimeError con el número de filas) si la tabla tiene datos; vacía, quita las vistas que la leen y la tabla con `legacy_alter_table=ON` y restaura el pragma. `git grep` previo: fuera de pruebas sólo la crean `m000_base_schema.py` y la 115 (corren antes) y la mencionan docstrings; ningún lector ni escritor vivo. Prueba: `tests/integration/test_migration_402_drop_cuentas_por_cobrar.py` (vacía → se borra con índice y vista; con filas → falla y no toca nada; sin tabla → nada).
4. Reglas de SALES-001 (permiso del gerente `POS.precio.sobrescribir`; con Precios caído se rechaza cambiar cantidad o cliente) → «Sí». Sin código: confirmadas tal como están en `daace627`.
- **Estado final de SDLC-SALES-001: LISTO** (falla del motor + bajo el mínimo al agregar línea, ambos con `POS.precio.sobrescribir`, motivo y rastro).
- `ba3689fe`: las 2 pruebas F02 de `tests/integration/crm43/test_audit_d9f2bca_credit.py` sembraban la tabla retirada (su fixture corre el motor completo); ahora verifican que la tabla no existe y que el límite completo queda disponible.
- **Pruebas tras las decisiones (2026-11-16):** ventas + POS + cobro, Caja, crédito, crm43, customers, finance, migraciones 115/402 y guardias `test_standalone_migrations_registered.py`, `test_known_failures_only_shrink.py`, `test_customers_crm_does_not_duplicate_cxc.py`, `test_no_schema_changes_outside_migrations.py` y `test_cash_register_schema_lives_in_migrations.py`: 1745 passed, 5 xfailed y 2 failed (las F02, corregidas en `ba3689fe`; su archivo después: 6 passed). Motor completo desde cero: 356/400/401/402 aplicadas y `cuentas_por_cobrar` ausente.
