# Lote 23 — Mercado Pago (ronda 2)

- **Rama:** `fix/lote-23`, que sale de `claude/erp-financial-bounded-context-uqxz6b` en `f1ec7503`.
- **Fecha:** 2026-12-01. El límite de uso cortó el lote una vez (durante PAY-008). Se retomó sin
  rehacer nada.
- **Orden:** SDLC-PAY-007, 008, 010, 016 y 018. SDLC-PAY-017 no se procesó.
- **Base reutilizada:** el dominio `backend/domain/payments` de `8149a17c`/`bc998a67`, que ya hace
  la revalidación antes de un replay idempotente. Se extendió; no se duplicó.

## Estado por ítem

| Ítem | Estado | Commits |
|---|---|---|
| SDLC-PAY-007 | **LISTO** | `01da4add` |
| SDLC-PAY-008 | **LISTO** | `9d1d316e`, `f4f59e9f` |
| SDLC-PAY-010 | **LISTO** | `86b62ba3` |
| SDLC-PAY-016 | **LISTO** | `fc175130` |
| SDLC-PAY-018 | **BLOQUEADO** (parcial) | `411affd4` |
| SDLC-PAY-017 | **ESPERA** | — |

### SDLC-PAY-007 — contexto de pagos: intención, estados, puerto y ACL

**Antes no había:**

- estado DESCONOCIDO;
- persistencia;
- puerto de proveedor;
- traducción de estados externos.

**Qué cambió:**

- **Dominio:**
  - Nuevo estado `UNKNOWN`.
  - `apply_provider_snapshot`:
    - un estado tardío nunca retrocede uno final;
    - una aprobación que llega después de REJECTED/CANCELLED/EXPIRED queda en `REVIEW_REQUIRED`;
    - toda aprobación se revalida: referencia, importe y moneda.
  - `PaymentProviderPort` y `ProviderPaymentSnapshot` (`backend/domain/payments/ports.py`).
- **ACL:** `backend/infrastructure/payments/mercado_pago_status_acl.py`, con una tabla explícita de
  estados. Lo que no reconoce cae en `UNKNOWN`.
- **Proveedor falso:** `backend/infrastructure/payments/fake_provider.py`.
- **Migración 460** y repositorio/UoW de `payment_intents`.
- **Casos de uso** en `backend/application/payments/use_cases.py`:
  - crear: idempotente por `operation_id`; la intención se guarda antes de llamar al proveedor; un
    timeout la deja en UNKNOWN; un reintento reusa el `idempotency_key`;
  - consultar;
  - cancelar: nunca borra un pago ya aprobado.
- **Flag por sucursal** verificado en el backend: `pagos.mercado_pago`, apagado por omisión.

**Pruebas:**

- `tests/unit/domain/payments/test_payment_intent_provider_status.py`;
- `tests/integration/payments/test_payment_intent_use_cases.py`.

### SDLC-PAY-008 — la venta espera el pago verificado

**Qué cambió:**

- `backend/application/sales/use_cases/electronic_payment_use_cases.py`:
  - **Iniciar:** la venta pasa a PAYMENT_PENDING, la mercancía queda reservada y se crea la
    intención. No hay pago, ni `SALE_COMPLETED`, ni Caja, ni asiento, ni puntos.
  - **Resolver:** consulta al proveedor.
    - Aprobado: la venta vuelve a cobro, se registra el pago MP con el id del proveedor y se completa
      por `CheckoutSaleUseCase`.
    - Rechazado, expirado, cancelado o en revisión: la venta vuelve a cobro sin efectos y la reserva
      sigue.
  - **Cancelar.**
- **Dominio:** desde PAYMENT_PENDING sólo se vuelve a CHECKOUT_PENDING. Se quitaron las transiciones
  a COMPLETED, ACTIVE y CANCELLED, que nadie usaba. En ese estado tampoco se paga, se anula ni se
  canjea.
- **Revisión del diff (`f4f59e9f`):** el importe electrónico se pide en centavos.

**Pruebas:**

- `tests/integration/sales/test_sale_waits_for_electronic_payment.py`:
  - aprobado;
  - rechazado;
  - expirado;
  - aprobación tardía;
  - cancelado;
  - sin flag;
  - bloqueo mientras espera.
- Se ajustaron dos pruebas que fijaban el comportamiento defectuoso, porque cobraban y completaban en
  PAYMENT_PENDING:
  - `tests/unit/test_sales_domain.py::test_full_checkout_lifecycle`;
  - `tests/unit/test_sales_hardware.py`.

### SDLC-PAY-010 — webhook central e inbox durable

**Verificador `x-signature`:**

- ventana de `ts` de 300 s;
- `data.id` se toma del query;
- las cabeceras no distinguen mayúsculas.

`tests/unit/integrations/test_webhook_endpoint_and_verifier.py` se reescribió porque usaba un `ts`
fijo y la cabecera inventada `data_id`.

**Ruta** `POST /api/v1/payments/webhooks/mercadopago`:

- archivo `backend/api/routers/payment_webhooks.py`, montado en `backend/api/main.py`;
- responde 503 mientras no se configure `app.state.payment_webhook_receiver`;
- el cuerpo tiene un límite de 64 KiB;
- el parsing es estricto;
- valida cuenta y ambiente;
- guarda el evento antes del 200 y deduplica por id de notificación (migración 461).

**Worker** `ProcessProviderNotificationsUseCase`:

- sólo consulta al proveedor;
- compara monto, moneda, referencia y cuenta;
- reintenta con backoff exponencial;
- manda a dead-letter al agotar los intentos;
- las métricas salen de `inbox_metrics`.

**Pruebas:** `tests/integration/payments/test_payment_webhook_inbox.py`. Cubre:

- firma inválida;
- replay;
- duplicado;
- fuera de orden;
- cuerpo, monto y cuenta manipulados;
- recurso desconocido;
- dead-letter.

### SDLC-PAY-016 — pago mixto con porción electrónica

**Qué cambió:**

- `ensure_fully_paid` compara al centavo con `ROUND_HALF_UP` (`to_cents`).
- `NumericInput.decimal_value()` lee el texto mostrado, no el float.
- Un pago MP aprobado por el proveedor no se anula ni se borra al cancelar la venta
  (`payment_void_use_cases._ensure_not_provider_approved`).
- Fidelidad ya evaluaba la elegibilidad por componente. Ahora hay una prueba de regresión.

**Pruebas:**

- `tests/integration/sales/test_mixed_payment_with_electronic_portion.py`, con 500 = 200 efectivo +
  300 MP:
  - éxito;
  - rechazo con compensación explícita;
  - aprobación tardía;
  - el pago aprobado no se borra.
- `tests/unit/sales_pos/test_mixed_payment_rounding_and_capture.py`.

### SDLC-PAY-018 — BLOQUEADO (parcial)

**Hecho:** `RegisterTreasuryMovementUseCase` rechaza un DEPOSIT contra REVENUE, OTHER_INCOME o
CONTRA_REVENUE. Eso cierra el ingreso duplicado y también aplica al ajuste de conciliación. Prueba:
`tests/integration/finance/test_deposit_never_against_revenue.py`.

**Falta:** la liquidación «Debe banco neto + comisión + IVA acreditable / Haber procesador bruto».
La pregunta abierta en `BACKLOG.md` es **«¿Qué cuentas usan la comisión y el IVA?»**. La tarifa ya
está decidida: es configurada.

### SDLC-PAY-017 — ESPERA

Depende de SDLC-ARQ-HYB-001/002, que no están hechos.

## Migraciones

- **460** `payment_intents` y el flag `pagos.mercado_pago`.
- **461** `payment_provider_events`.

Ambas están registradas en `backend/infrastructure/db/migrations/engine.py` y documentadas en
`migrations/MIGRATION_LOG.md`. Se probaron sólo en bases en memoria. El DDL vive en la propia
migración, así que no crece la lista blanca de DDL.

## Pruebas finales

- `python -m compileall -q .`: sin errores.
- **Arquitectura**, archivos de pagos, finanzas, caja, ventas, migraciones, UUID, dinero,
  `test_known_failures_only_shrink.py`, `test_standalone_migrations_registered.py` y
  `test_clean_birth_guardrails.py`: **243 pasan, 1 skip**. No se corrió
  `test_uuidv7_cutover_protection.py`.
- **Caja, finanzas, integraciones y pagos** (unit + integration): **890 pasan**.
- **Ventas/POS** (`tests/unit/test_sales_*`, `test_pos_*`, `sales_pos`, `tests/integration/sales`,
  checkout, loyalty, UI de spinbox): **1137 pasan, 3 xfail, 1 falla preexistente**.

## Fallos preexistentes

No los causó este lote. Ninguno está en `tests/known_failures.txt`.

- `tests/unit/test_sales_payment.py::...test_credit_approved_records_payment_and_registers_cxc`:
  espera el `operation_id` `"{sale_id}:receivable"`. SDLC-CORE-002 (`77f15806`) lo cambió a
  `derived_uuidv7`.
- `tests/integration/integrations/test_mercadopago_credential_resolver.py`, 3 pruebas: importan el
  módulo legacy `services`, que ya se eliminó.
- `tests/integration/test_phase0_phase1_scaffolding.py`: faltan
  `backend/infrastructure/updater/version_checker.py` y `update_installer.py`.

## Supuestos

- **Aprobación tardía:** una aprobación que llega cuando la intención ya se dio por rechazada,
  cancelada o expirada queda en `REVIEW_REQUIRED`. No se aplica sola y no se pierde.
- **Pago con faltante:** si al iniciar el cobro electrónico no hay existencia, la venta espera sin
  reserva. El cobro final pide la autorización de siempre.
- **Pago rechazado:** la reserva sigue mientras la venta está en cobro. La consume el siguiente cobro
  o la libera cancelar la venta.
- **Cobro manual de MP:** sigue igual (ADR-MP-006). Los puntos sólo se generan con `SALE_COMPLETED`,
  que en el flujo con intención llega después de la aprobación.
- **Notificaciones `payment` sin intención conocida:** se ignoran. Point y QR avisan con `order`, y
  lo que falte lo cubre la conciliación (PAY-011).
- **Sin conectar:** no hay UI (PAY-013), ni proveedor real (PAY-009), ni composición del receptor
  con secreto en producción. Tampoco hay permisos propios de pagos (PAY-023): se usa
  `POS.pago.mercado_pago` de Ventas.
- **Tabla de estados de MP:** no se verificó contra la documentación oficial. Se revalida en PAY-009.
