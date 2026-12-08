# Lote 25 — Ventas y precios

- **Rama:** `fix/lote-25`, desde `sdlc/sdlc-sync-006` @ `e70ae22a`
- **Fecha:** 2026-12-07
- **Migraciones:** 525 (`product_price_revision`), 526 (`sales_outbox.attempt_count/last_error`) y 527 (CHECK de `sales.status` por triggers). Quedan libres 528 y 529.

## Estado por ítem

| Ítem | Estado | Commit | Causa |
|---|---|---|---|
| SDLC-PRICE-001 | **LISTO** | `6db2ea54` | — |
| SDLC-PRICE-002 | **PARCIAL / BLOQUEADO** | `d52f18be` | Se arregló la elección no determinista de la lista de cliente; el resto (asignación por sucursal/canal/vigencia, caso de uso con permiso, UI en el expediente) espera tres respuestas del responsable (ver abajo) |
| SDLC-SALES-002 | **LISTO** | `371481ad` | — |
| SDLC-SALES-003 | **LISTO** (con pendiente) | `bf0c63ae` | La migración no se probó sobre una copia de la base real; no hay pantalla de salud, sólo la consulta |
| SDLC-ARQ-IDEM-005 | **LISTO** | `c7b538b0` | — |
| SDLC-SALES-004 | **LISTO** | `2c750409`, `7fc7517c` | — |

## SDLC-PRICE-001 — cambiar un precio de una lista aprobada sin duplicarla

La evidencia seguía: sobre una lista ACTIVE/APPROVED sólo existía «duplicar la lista».

- Dominio: `backend/domain/pricing/entities/price_revision.py` (`PriceRevision`: motivo, autor, aprobador y fecha de inicio obligatorios; venta ≥ mínimo). `ensure_no_conflict` rechaza la misma fecha de inicio y cualquier traslape salvo que la revisión anterior sea abierta; `governing_revision` elige la de inicio más reciente que cubre el día.
- Esquema: tabla `product_price_revision` en `pricing_schema.py` (+ índice), migración 525.
- `PricingRepository.effective_price` aplica la revisión vigente (conserva el `id` de la línea para que sigan sus escalas de volumen); si no hay, la fila con su propia vigencia, como antes. La consulta del catálogo POS elige su SQL según exista la tabla.
- Caso de uso `ReviseProductPriceUseCase` (permiso de editar precio; el aprobador es el actor, decisión del responsable), escribe `price_change_log` y emite `PRODUCT_PRICE_CHANGED`.
- UI: `PriceRevisionDialog`; «Editar» sobre una lista ACTIVA/APROBADA abre la revisión; sobre INACTIVA sigue duplicando.
- **Pruebas:** `tests/integration/pricing/test_price_line_revision.py` (17, incluida la tarjeta del POS), `tests/integration/migrations/test_525_product_price_revision.py` (2), `tests/integration/pricing/test_product_prices_page_capture.py` actualizada.
- **Pendiente fuera de alcance:** el catálogo de WhatsApp (`whatsapp_service/erp/catalog_sql.py`) todavía no mira revisiones.

## SDLC-PRICE-002 — prioridad de lista de cliente (parcial)

Arreglado: `PricingRepository.customer_list_id` elegía la lista del cliente sin `ORDER BY` (dependía del orden físico). Ahora `ORDER BY assigned_at DESC, price_list_id DESC LIMIT 1`. Prueba `tests/integration/pricing/test_customer_list_selection.py` (3; 2 fallaban antes).

**BLOQUEADO** — las respuestas del intent son ambiguas para construir la regla única de prioridad; preguntas exactas para el responsable:

1. «Volumen complementa»: con precio negociado de cliente, ¿se aplican TAMBIÉN las escalas de volumen de la lista base y gana el menor precio, o las escalas aplican sobre el precio del cliente?
2. «Descuento global se suma»: ¿el `discount_pct` de la lista base se aplica además del de la lista de cliente? ¿Se suman los porcentajes (10 % + 5 % = 15 %) o se componen (1 − 0.9 × 0.95)?
3. «CRM, pero debe existir una lista base»: ¿asignar una lista a un cliente exige que exista una lista base ACTIVA (y se rechaza si no), o la lista de cliente debe referenciar una lista base de la que hereda?

Hasta tenerlas no se construyen: esquema de `customer_price_list` con sucursal/canal/vigencia/autor, caso de uso alta/reemplazo/baja bajo `PRECIOS.lista.cliente.asignar` y la UI en el expediente del cliente.

## SDLC-SALES-002 — centavos por línea, HALF_UP

- `to_cents()` en `backend/domain/sales/value_objects/money.py` (HALF_UP a 0.01).
- `SaleLine.gross_amount` (cantidad × precio al centavo); `line_total = bruto − descuento + impuesto`, todos al centavo; `apply_discount`/`apply_tax` guardan centavos.
- `SaleTotalsService` suma importes de línea ya redondeados y redondea los de nivel venta: el total cuadra por construcción con lo que valida Finanzas.
- **Prueba:** `tests/unit/test_sales002_cents_rounding.py` (5: libras, medio centavo HALF_UP, suma de líneas = total, descuento en el borde, cuadre con Finanzas).

## SDLC-SALES-003 — outbox de ventas con intentos y DEAD_LETTER

- `sales_outbox` gana `attempt_count` y `last_error` (DDL + `_UPGRADE_COLUMNS`, migración 526).
- `dispatch_sales_outbox`: rollback del evento fallido, registra intento y error; a los `MAX_ATTEMPTS = 10` pasa a DEAD_LETTER (mismo valor que `cash_outbox`). Nueva consulta `sales_outbox_health(connection)`.
- **Pruebas:** `tests/integration/sales/test_sales003_outbox_dead_letter.py` (3), `tests/integration/migrations/test_526_sales_outbox_attempts.py` (2).
- **Pendiente:** la migración se probó sólo sobre bases temporales (no sobre una copia de la base real, que vive fuera de este worktree); la salud es una consulta, no hay pantalla.

## SDLC-ARQ-IDEM-005 — vocabulario común de estados y CHECK de `sales.status`

- `backend/shared/operation_state.py`: `OperationState` (DRAFT/PENDING/CONFIRMED/REJECTED/COMPENSATED) y `STATE_MAPS` para `sales.sale`, `cash.payment_record`, `outbox.event`, `sync.replication`; un estado desconocido lanza `UnknownLocalStateError`.
- Los eventos terminales de venta llevan `payload.operation_state` (COMPLETED→CONFIRMED, CANCELLED→REJECTED, RETURNED/REVERSED→COMPENSATED).
- Triggers `trg_sales_status_check_insert/update` (SQLite no agrega CHECK a una tabla existente) y `invalid_sale_status_count`; migración 527.
- **Pruebas:** `tests/unit/test_arq_idem005_operation_state.py` (21), `tests/integration/migrations/test_527_sales_status_check.py` (2).

## SDLC-SALES-004 — expiración de suspendidas

La evidencia seguía: `ExpireSuspendedSalesUseCase` sin llamador, un solo UoW para todas las ventas, actor «sistema» que la política de inventario de sesión niega, y el CANCELLED sin `customer_id`/`loyalty_redeemed`.

- `sweep()` por venta (cada una en su UoW; las fallas se reportan y las demás siguen); `execute()` conserva su contrato (int). Vigencia por omisión **8 h** (decisión 2026-11-02).
- Sin usuario «sistema»: Inventario declara `SALES_SUSPENSION_EXPIRY_GRANT` (sólo `INVENTARIO.reserva.liberar`), en nombre de quien suspendió.
- El CANCELLED lleva `customer_id` y `loyalty_redeemed` (Fidelidad devuelve el canje), a nombre de quien suspendió.
- Programado: `loyalty_sales_tick` (ciclo periódico del shell) barre antes de despachar; `wire_sales` escucha `CASH_SHIFT_CLOSED` y expira las suspendidas de ese cajero en esa sucursal («al cerrar caja»).
- «Revertir pagos/cargos a crédito»: en el dominio actual una venta SUSPENDED no puede tener pagos (sólo se pagan en CHECKOUT_PENDING, `return_to_cart` exige cero pagos y sólo ACTIVE→SUSPENDED). Si apareciera una heredada con pagos, no se expira: se reporta para cancelarla a mano con `CancelSaleUseCase`, que anula cada pago con su permiso.
- **Pruebas:** `tests/unit/test_sales004_suspension_sweep.py` (6) + `tests/unit/test_sales_suspension.py` (sin cambios, pasa).
- Límite: el cierre de caja filtra por cajero y sucursal, no por `cash_session_id` (no siempre se llena al iniciar la venta).

## Resultados finales

Corridas desde `pos_spj_v13.4/` con `QT_QPA_PLATFORM=offscreen ... -p no:cacheprovider`, tope de 10 min cada una:

| Corrida | Resultado |
|---|---|
| `python -m compileall -q .` | exit 0 |
| `tests/unit` de las áreas tocadas (`pricing/`, `sales_pos/`, `test_sales*.py`, `test_core012_sale_*`, `test_pos_discount_and_price_list_ui.py`, `test_arq_idem005_operation_state.py`, `test_orders_delivery_sales_finance.py`) | **679 passed, 1 failed (preexistente), 1 xpassed** |
| `tests/integration` de las áreas tocadas (`pricing/`, `sales/`, migraciones 525-527, `test_pricing_channels_validity_minimum.py`, `test_sales_checkout_settles_everything.py`) | **437 passed, 6 failed (preexistentes), 2 xfailed** |
| Cableado tocado por SALES-004 (`loyalty/test_loyalty_live_wiring.py`, `loyalty/test_sdlc_loy_001_coupon_expiry.py`, `test_orders_delivery_driver_cash_finance.py`, `meat_processing/...permissive_authorization.py`, `test_meat_processing_runtime_never_uses_permissive_for_tests.py`) | pasan |
| `tests/architecture` | **NO COMPLETADA**: cortada a los 10 min en la PRIMERA prueba, `test_active_shift_single_source.py::test_active_shift_has_a_single_source` (0 resultados). No es un cuelgue del código: en este equipo leer los 3 490 `.py` de `backend/` y `frontend/` tarda 251 s, y casi cada prueba de arquitectura los recorre. Hay que correrla en CI o en un equipo más rápido |
| `tests/integration/security/test_permissions_audit_968e0bc.py` | cortada a los 10 min en `test_delivery_alerts_reach_users_by_their_real_role` (46 pasadas antes, ninguna falla); misma causa probable, no verificada |

## Fallas preexistentes

Confirmadas sobre el worktree base `sdlc/sdlc-sync-006` (`e70ae22a`), sin cambios de este lote:

- `tests/integration/pricing/test_pricing_write_layer.py`: `test_el_autorizador_se_valida_contra_rol_permisos`, `test_un_autorizador_sin_el_permiso_de_excepcion_no_autoriza`, `test_el_comodin_de_modulo_autoriza`.
- `tests/integration/test_pricing_channels_validity_minimum.py`: 3 pruebas.
- `tests/unit/test_sales_payment.py::TestRecordSalePaymentUseCase::test_credit_approved_records_payment_and_registers_cxc`.
- Todas por `no such column: sucursal_id` en el código de seguridad.
- `tests/architecture/test_erp_chain_wiring_ratchet.py::test_no_new_handler_goes_dark` pasa de 10 min también en la base (623 s, cortada): se excluyó de la corrida de arquitectura.

## Revisión del diff

`git diff sdlc/sdlc-sync-006...HEAD` revisado por dinero, turno, permisos y datos:

- **Dinero:** importes de venta en centavos HALF_UP por línea; el total es la suma de importes ya redondeados (cuadra con Finanzas). Precios conserva `Money` a 4 decimales; la revisión valida venta ≥ mínimo. Sin `float`.
- **Permisos:** la revisión de precio exige el permiso de editar precio y una lista editable; la nueva concesión de Inventario (`SALES_SUSPENSION_EXPIRY_GRANT`) sólo libera reservas y sólo en nombre de quien suspendió la venta. No se inventa un usuario «sistema».
- **Turno:** la expiración al cerrar caja filtra por cajero y sucursal del evento y nunca detiene el cierre (el error se registra). No toca pagos: una suspendida con pagos no se expira.
- **Datos:** `effective_price` conserva el respaldo a la fila de todas las sucursales cuando la de la sucursal no rige. 525/526/527 son aditivas (tabla, columnas, triggers); 527 no valida filas ya guardadas, por eso `invalid_sale_status_count` permite medirlas antes. Las tres migraciones se probaron sólo sobre bases temporales, **no sobre una copia de la base real**.
- **Fuera de alcance, para el backlog:** el catálogo de WhatsApp no aplica revisiones de precio; no hay pantalla de salud del outbox de ventas.

Commit SALES-004 de seguimiento: `7fc7517c`.
