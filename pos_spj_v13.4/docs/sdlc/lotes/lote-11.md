# Lote 11 — Inventario, compras y producción

Rama `fix/lote-11` desde `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`.
Orden: SDLC-INV-001, SDLC-LOSS-001, SDLC-PROC-002, SDLC-TRF-001, SDLC-TRF-003, SDLC-INV-003.

_(en curso — se actualiza por ítem)_

## SDLC-INV-001 — parcial (ajustes y conteos)

- Ajuste posteado → `INVENTORY_ADJUSTMENT_REGISTERED` en `inventory_outbox` (valuado con
  `PricingReadFacade.unit_cost`, neto) → `dispatch_inventory_outbox` en `finance_periodic_tick`
  → `InventoryAdjustmentHandler` (ahora suscrito en `wire_finance`).
- Reverso del ajuste → `INVENTORY_ADJUSTMENT_REVERSED` → `InventoryAdjustmentReversedHandler`.
- Prueba: `tests/integration/inventory/test_sdlc_inv001_adjustment_finance.py`.
- Cuarentena → Mermas: pendiente (depende de SDLC-LOSS-001).

## SDLC-LOSS-001 — en curso (sólo investigado, sin código)

- Ventanas previas sólo investigaron (sin cambios revertidos). Las decisiones están respondidas
  (umbral 5 % ajustable; revaluación = reversa + asiento nuevo), así que NO queda bloqueado: se construye ahora.
- Plan: (A) Finanzas reversa+nuevo en revaluación y consumidor de LOSS_INVENTORY_REVERSED; (B) caso de uso
  revisar/aprobar con MERMA.aprobar, segregación y umbral; (C) página Pendientes.
