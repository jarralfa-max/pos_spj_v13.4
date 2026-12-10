# SDLC-SALES-008 — Ninguna cancelación de venta queda en Auditoría (`audit_logs`)

- **Prioridad:** P1
- **Nivel de riesgo:** T0
- **Origen:** decisión del responsable del 2026-12-09 sobre la pregunta de SDLC-SALES-004 (ronda 4)
- **Estado:** aprobado (2026-12-09, Alfred)
- **Depende de:** SDLC-SALES-004

## Problema
Cancelar una venta (antes de cobrar, con pagos que se anulan y compensan), anular un pago o revertirla mueve dinero e inventario, pero no deja fila en `audit_logs`, la tabla que muestra la pantalla de Auditoría. Sólo la expiración automática de suspendidas (SDLC-SALES-004, `fix/lote-25` 589bd9aa) y el traspaso de una venta reanudada escriben ahí.

## Evidencia
- `backend/application/sales/use_cases/lifecycle_use_cases.py:176-200`: `CancelSaleUseCase` anula pagos y cancela la venta; no llama a `record_sales_audit_entry`.
- `backend/application/sales/use_cases/lifecycle_use_cases.py:148`: único llamador de `record_sales_audit_entry` en la base (`SALE_RESUME_TRANSFERRED`).
- `backend/application/sales/use_cases/payment_void_use_cases.py:118` (`VoidSalePaymentUseCase`) y `backend/application/sales/use_cases/return_use_cases.py:208` (`ReverseSaleUseCase`): sin fila en `audit_logs`.
- `backend/application/use_cases/finance/register_sale_credit_charge_use_case.py:68` (`VoidSaleCreditChargeUseCase`) y `backend/application/commercial_instruments/use_cases/voucher_use_cases.py:364` (`CancelPrepaidVouchersForSaleUseCase`): compensaciones derivadas de una cancelación, por revisar en el Design.
- Reporte `docs/sdlc/lotes/lote-25.md` (rama `fix/lote-25`), sección «Ajustes por decisiones del 2026-12-09»: la cancelación manual no escribe en `audit_logs` (prueba `tests/unit/test_sales004_expiry_audit_logs.py`, caso 4).

## Impacto
Alto: una cancelación devuelve dinero al cliente, anula CxC o vales y libera inventario sin rastro visible para quien audita; no se puede responder quién canceló, cuándo, por qué ni qué se devolvió.

## Objetivo
- Toda cancelación, anulación de pago y reversión de venta deja una fila en `audit_logs` con actor, sucursal, venta, motivo, estado antes/después y lo devuelto/compensado, en la misma transacción que la operación (si la auditoría no se puede escribir, la operación no se confirma).
- Una prueba fija que cada caso de uso que cancela o revierte una venta escribe la fila.

## Alcance
- **Incluye:** cancelación antes de cobrar, anulación de pago, reversión/devolución, expiración (ya hecha en SDLC-SALES-004, sólo verificar consistencia de acción y campos); guardia que impida un caso de uso de cancelación nuevo sin auditoría.
- **No incluye:** auditoría de otras áreas (Caja, Finanzas, Inventario) más allá de lo que la propia cancelación ya registra en sus bitácoras.

## Restricciones
`CLAUDE.md`; mismo mecanismo `record_sales_audit_entry`; sin SQL en la UI; sin cambiar el resultado de las operaciones.

## Trabajo previo relacionado
SDLC-SALES-004 (`fix/lote-25`); auditoría de ventas SALES-AUD (V02, «compensar y avisar»).

## Preguntas abiertas
- ¿Las compensaciones derivadas (CxC, vales prepagados) llevan fila propia o van dentro de la fila de la cancelación?
