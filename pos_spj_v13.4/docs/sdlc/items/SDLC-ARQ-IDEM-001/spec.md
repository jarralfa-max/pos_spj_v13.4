# SDLC-ARQ-IDEM-001 — Especificación

- **Intent:** `items/SDLC-ARQ-IDEM-001/intent.md` (aprobado el 2026-10-29, Alfred; `BACKLOG.md` «Decisiones aprobadas»)
- **Nivel:** T0 (toca `sales` y `migrations/`)
- **Estado:** aprobado por autopiloto (2026-11-02) — pendiente de revisión humana en el PR

Rutas relativas a `pos_spj_v13.4/`. Toda ruta:línea se leyó en la rama base `claude/erp-financial-bounded-context-uqxz6b` @ `1c4786a7`.

## Situación actual (evidencia)

1. El presentador genera un `operation_id` nuevo en cada llamada: `frontend/desktop/modules/sales_pos/sales_pos_presenter.py:128` (`open_sale`), `:135` (`start_sale`), `:412` (`record_payment`), `:417` (`begin_checkout`), `:425` (`checkout_sale`); el generador es `_new_op()` en `:664-667` (UUIDv7 de `backend/shared/ids.py`).
2. `RecordSalePaymentUseCase.execute` (`backend/application/sales/use_cases/payment_use_cases.py:56-130`) no consulta `operation_id` en ningún punto: valida permiso (`:66`), carga la venta (`:71`), valida crédito (`:83-93`), **aparta el vale** (`:95-105`), registra el pago en el agregado (`:107-110`), registra el cargo a crédito (`:118-122`), guarda (`:124`) y emite `PAYMENT_RECORDED` (`:125-128`). Dos llamadas con el mismo `operation_id` producen dos pagos.
3. `Sale.record_payment` (`backend/domain/sales/entities.py:421-439`) sólo topa por saldo con `SalePaymentPolicy.ensure_amount_allowed` (`backend/domain/sales/policies/payment_policy.py:42-51`), y el efectivo admite exceder el saldo («sólo el efectivo admite cambio»): un segundo pago en efectivo idéntico **sí** entra.
4. `sale_payments` no tiene `operation_id` (`backend/infrastructure/db/schema/sales_schema.py:117-125`); tampoco `sale_payment_voids` (`:144-156`). El repositorio inserta/hidrata sin él (`backend/infrastructure/db/repositories/sales/sale_repository.py:128-140`, `:366-371`).
5. La caja y el asiento se derivan de `sale.payments` en el cobro: `CheckoutSaleUseCase` llama `SalesCashEffectsClient().record_completed_sale(..., payments=sale.payments, ...)` (`backend/application/sales/use_cases/checkout_use_cases.py:156-162`). Un pago duplicado se convierte en efecto de caja y en asiento duplicados/inflados.
6. Precedentes que se reutilizan:
   - Dedup por operación al crear venta: `StartSaleUseCase` (`backend/application/sales/use_cases/cart_use_cases.py:53-56`, `uow.sales.get_by_operation_id`).
   - «Misma clave, otra operación → conflicto, no éxito»: `direct_purchase_use_cases.py:216-231` (código `IDEMPOTENCY_CONFLICT`, auditoría C19). Mismo código en `purchase_order_use_cases.py:136`, `supplier_invoice_use_cases.py:270`, `payroll_use_cases.py:118`.
   - Columna agregada a una tabla de esquema canónico desde su módulo de esquema, ejecutado sólo por una migración: `backend/infrastructure/db/schema/pricing_schema.py:154-171`, `hr_schema.py:501-509`; migraciones que delegan en `create_sales_schema`: `migrations/standalone/288_sales_commercial_folio.py`, `341_sales_payment_voids.py`.
7. El diálogo de cobro (`frontend/desktop/modules/sales_pos/dialogs/payment_dialog.py:331-383`) ya evita re-registrar en un reintento las líneas contadas en `self._recorded` (`:344-363`), pero si `record_payment` se aplica en el backend y la respuesta no llega a contarse (excepción después del commit, doble disparo del manejador), el siguiente «Confirmar» la vuelve a enviar con **otro** `operation_id`, así que ninguna defensa del backend podría reconocerla.
8. Abrir venta ya es idempotente por estado: `OpenSaleForCashierUseCase` reutiliza el borrador vacío del cajero antes de crear otro (`cart_use_cases.py:95-104`); `BeginSaleCheckoutUseCase` sobre una venta ya en cobro responde `resumed=True` (`backend/application/sales/use_cases/lifecycle_use_cases.py:174-186`).
9. Pruebas existentes: `tests/ui/test_operations_standard_dialogs.py::test_payment_retry_keeps_recorded_lines_and_accepts_once` (sólo el diálogo, con presentador falso); `tests/unit/test_pos_checkout_dialogs.py::test_reintentar_el_cobro_no_duplica_pagos` falla de antes (`docs/sdlc/baseline/2026-10-28.md:35`, ítem SDLC-CORE-010). Doble envío al caso de uso: ninguna.

## Comportamiento esperado

- **R1 — Una intención, un `operation_id`.** Cada línea de pago que el cajero agrega en el diálogo recibe su `operation_id` (UUIDv7 vía el presentador) la primera vez que se envía al backend, y ese mismo id viaja en cada reintento de esa línea. *(Redacción corregida en Test por hallazgo menor M6 de la revisión independiente: decía «en el momento de agregarse»; el efecto sobre reintentos es el mismo.)* «Iniciar cobro» usa un único id por diálogo. El diálogo nunca fabrica ids: los pide a `SalesPosPresenter.new_operation_id()`, que usa `backend/shared/ids.py::new_uuid` (REGLA CERO).
- **R2 — Repetición = resultado original.** Si `RecordSalePaymentUseCase` recibe un `operation_id` ya aplicado a un pago de **la misma venta**, con el mismo método y (salvo vale) el mismo monto, no registra nada: ni pago, ni vale apartado, ni cargo a crédito, ni evento; responde `success=True`, `replayed=True`, el `payment_id` original y el DTO actual de la venta.
- **R3 — Misma clave, otra operación → conflicto.** Si el `operation_id` ya se usó en un pago de otra venta, con otro método o con otro monto, responde `IDEMPOTENCY_CONFLICT` sin efectos (precedente C19, evidencia 6).
- **R4 — Pago anulado.** Si el `operation_id` corresponde a un pago que luego se anuló (`sale_payment_voids`), la repetición tampoco lo vuelve a registrar: responde `replayed=True, voided=True` (§10/§12: «reenvío … nunca produce una segunda venta o movimiento»; §12: nunca borrar trazabilidad). Para cobrar de nuevo el cajero agrega una línea nueva (id nuevo).
- **R5 — Garantía estructural.** La base impide dos pagos con el mismo `operation_id` (índice único parcial; filas históricas con `NULL` permitidas). Deshabilitar el botón no basta (§12).
- **R6 — Efectos derivados únicos.** Como la caja y el asiento salen de `sale.payments` en el cobro (evidencia 5), R2 garantiza un solo movimiento de caja y un solo asiento balanceado por pago repetido.
- **Permisos y sucursal:** la repetición sigue exigiendo el permiso del método y el alcance de sucursal (la verificación de permiso y `_load_sale` corren antes de la búsqueda), de modo que un replay no es un atajo de autorización.
- **Offline / multi-sucursal:** sin cambio de comportamiento; la deduplicación es local a la base SQLite de la caja (decisión aprobada 2026-11-02, SDLC-ARQ-HYB-001: cajas autónomas offline-first). El `operation_id` es UUIDv7 global, así que el índice no colisiona entre sucursales.
- **Llamadores sin id estable** (Pedidos/Delivery: `backend/infrastructure/integrations/orders_delivery_sales_client.py:111-121`, que ya pasa el `operation_id` de su propio caso de uso) obtienen la misma protección sin cambios.

## Diseño

Bounded context: Ventas (`sales`). Capas:

| Capa | Archivo | Cambio |
|---|---|---|
| domain | `backend/domain/sales/value_objects/sale_payment.py` | `SalePayment.operation_id: str \| None = None` (último campo); `create(..., operation_id=None)` valida UUIDv7 si viene. `SalePaymentVoid.operation_id` copiado en `of()`. |
| domain | `backend/domain/sales/entities.py` | `Sale.record_payment(..., operation_id=None)` lo pasa a `SalePayment.create`. Sin otra regla nueva. |
| infrastructure | `backend/infrastructure/db/schema/sales_schema.py` | Columna `operation_id TEXT` en `sale_payments` y `sale_payment_voids` (DDL born-clean) + paso de actualización idempotente (`ALTER TABLE … ADD COLUMN` si falta) + índices únicos parciales `ux_sale_payments_operation_id`, `ux_sale_payment_voids_operation_id` (`WHERE operation_id IS NOT NULL`). |
| infrastructure | `backend/infrastructure/db/repositories/sales/sale_repository.py` | Insertar/hidratar `operation_id` en pagos y anulaciones; nuevo `find_payment_by_operation_id(operation_id) -> dict \| None` (`sale_id, payment_id, method, amount, voided`), parametrizado. |
| application | `backend/application/sales/use_cases/payment_use_cases.py` | Tras permiso + `_load_sale`, `uow.sales.find_payment_by_operation_id(operation_id)`; R2/R3/R4 antes de crédito, vale y mixto. Pasa `operation_id` a `sale.record_payment`. |
| ui (presentador) | `frontend/desktop/modules/sales_pos/sales_pos_presenter.py` | `new_operation_id()`; parámetro opcional `operation_id` en `open_sale`, `start_sale`, `begin_checkout`, `record_payment` (si no viene, `_new_op()` como hoy). |
| ui | `frontend/desktop/modules/sales_pos/dialogs/payment_dialog.py` | Lista paralela `_operation_ids` (una por línea local, pedida al presentador al agregarla); un id de «iniciar cobro» por diálogo; ambos se reutilizan en cada «Confirmar». Sin SQL ni reglas. |

Contrato de `RecordSalePaymentUseCase.execute` (firma sin cambios):

- Primera vez: igual que hoy (`"Pago registrado"`, `sale=SaleDTO`), más `payment_id` en `data`.
- Repetición válida: `SaleResult.ok("Pago ya registrado", entity_id=sale_id, operation_id=…, sale=SaleDTO, payment_id=<original>, replayed=True, voided=<bool>)`.
- Conflicto: `SaleResult.fail("La operación ya registró otro pago; use una clave nueva", "IDEMPOTENCY_CONFLICT", operation_id=…)`.

El diálogo ya maneja `success=True` leyendo `sale.payments` (`payment_dialog.py:358-362`); con un replay el pago original ya está en la lista y el diálogo asocia el id correcto.

Lo que **no** se crea: ninguna tabla de «operaciones procesadas» nueva (eso es SDLC-ARQ-IDEM-002, que reutilizará `cash_processed_operations`); ningún id derivado. Cada intento usa un UUIDv7 propio, por lo que el diseño **no depende** de la pregunta abierta de SDLC-CORE-002 (UUIDv7 persistido vs. derivado).

## Datos y migraciones

- **356 — `migrations/standalone/356_sale_payment_operation_id.py`** (número reservado): si no existe `sales`, no hace nada; si existe, llama `create_sales_schema(conn)` (patrón 288/341), que agrega las columnas faltantes y los índices. Idempotente. Registrada en `migrations/engine.py` y documentada en `migrations/MIGRATION_LOG.md`.
- **Compatibilidad:** columnas nulas; las filas históricas quedan con `NULL` y el índice parcial las admite. Ninguna escritura dual ni lectura dual: el código nuevo siempre escribe el id; las filas viejas simplemente no lo tienen. PostgreSQL central (`migrations/pg/p003_central_sales_inventory.py:76-81`) no replica `operation_id` de pagos; fuera de alcance.
- **Prueba de migración:** sobre bases creadas en el directorio temporal (nunca un `.db` real): (a) base con el esquema de Ventas anterior (sin columna) y pagos existentes → correr 356 dos veces → columnas e índices presentes, pagos conservados con `NULL`; (b) base sin Ventas → no falla.
- **Reversa:** `DROP INDEX ux_sale_payments_operation_id; DROP INDEX ux_sale_payment_voids_operation_id;` y, con SQLite ≥ 3.35, `ALTER TABLE … DROP COLUMN operation_id` en ambas tablas, junto con revertir el código de este ítem (el repositorio nuevo escribe la columna).

## Seguridad y auditoría

- Sin permisos nuevos. Se mantienen `_PERMISSION_BY_METHOD` y `PAYMENT_MIXED` (`payment_use_cases.py:40-47,75-81`) y el alcance de sucursal de `_load_sale`.
- Sin SQL en UI: la búsqueda vive en el repositorio con parámetros.
- Trazabilidad: el `operation_id` queda en el pago y en su anulación; `PAYMENT_RECORDED` sigue llevándolo (`payment_use_cases.py:125-128`). La repetición no emite evento (no hubo efecto nuevo).
- Sin movimientos de dinero nuevos: los asientos siguen saliendo del flujo existente del cobro (CLAUDE.md regla 11); lo que cambia es que no se duplican.

## Criterios de aceptación

1. **CA1** — Dos `RecordSalePaymentUseCase.execute` con el mismo `operation_id`, misma venta/método/monto → una fila en `sale_payments` con ese `operation_id`; la segunda respuesta `success`, `replayed=True` y el mismo `payment_id`; un solo evento `PAYMENT_RECORDED` en `sales_outbox`.
2. **CA2** — Venta completa por la composición real del POS (`build_sales_pos_presenter`) con el pago enviado dos veces con el mismo `operation_id` y cobro → `cash_ledger_entries` tiene un único movimiento de la venta por el total, y `journal_entries` tiene un único asiento de venta con debe = haber = total.
3. **CA3** — Mismo `operation_id` con otro monto, otro método u otra venta → `IDEMPOTENCY_CONFLICT`, sin fila nueva ni evento.
4. **CA4** — Repetición de un `operation_id` de un pago ya anulado → no se registra de nuevo (`replayed=True, voided=True`), `sale.payments` sigue sin él.
5. **CA5** — Repetición de un pago con vale no aparta el vale por segunda vez (sin llamada a `reserve_voucher` en el replay).
6. **CA6** — La base rechaza dos filas de `sale_payments` con el mismo `operation_id` no nulo y admite varias con `NULL`.
7. **CA7** — Migración 356 sobre una base temporal con el esquema anterior y pagos existentes: agrega columnas e índices, conserva los pagos (`operation_id` NULL), es idempotente; sobre una base sin Ventas no falla; está registrada en `engine.py`.
8. **CA8** — Presentador: `record_payment(..., operation_id=X)` reenvía `X` al manejador; sin él, genera uno nuevo (UUIDv7). `new_operation_id()` devuelve UUIDv7 distintos.
9. **CA9** — Diálogo: si el primer «Confirmar» falla después de enviar el pago (la respuesta no se cuenta), el segundo «Confirmar» envía el mismo `operation_id` para esa línea y el mismo para «iniciar cobro»; líneas distintas llevan ids distintos.
10. **CA10** — Prueba de regresión (escrita antes del cambio) reproduce el doble pago: dos envíos con el mismo `operation_id` hoy producen dos pagos.

## Riesgos y alternativas descartadas

- **Concurrencia entre procesos sobre la misma venta:** `SaleRepository.save` borra y reinserta los pagos (`sale_repository.py:128`) y no compara versión; una carrera real entre dos procesos queda a cargo de SDLC-ARQ-IDEM-003/004. Aquí el índice único impide la fila duplicada y el POS usa una sola conexión por proceso.
- **Descartado: deduplicar sólo en el diálogo** (deshabilitar botón/contar líneas): §12 dice que no basta y el backend también lo usa Pedidos.
- **Descartado: id derivado (p. ej. hash venta+método+monto):** chocaría con dos pagos legítimos iguales y depende de la pregunta abierta de SDLC-CORE-002.
- **Descartado: replay del cobro (`checkout_sale`) y apertura de turno:** alcance de SDLC-ARQ-IDEM-002 / SHIFT-004; `checkout_sale` sigue con id por llamada.
- **Riesgo:** pruebas con presentadores falsos que no exponen `new_operation_id` o que comparan los kwargs exactos de `record_payment`; se actualizan sus dobles en el plan.

## Decisiones que requieren aprobación

Ninguna de negocio nueva. Todo sale de: intent (objetivo y alcance), `requisitos-arquitectura.md` §10 y §12, REGLA CERO de `docs/skills/SPJ_REFACTOR_SKILL.md`, decisión aprobada SDLC-ARQ-HYB-001 (cajas autónomas) y el precedente C19 del repositorio. Las dos elecciones técnicas (respuesta `replayed=True` en lugar de error; replay de un pago anulado tampoco re-registra) quedan explícitas para la revisión humana del PR.
