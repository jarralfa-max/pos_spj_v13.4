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

## SDLC-LOSS-001 — LISTO (pendiente: suites del módulo)

- Commits `2efbf1c8` (contable) y `df81f7f4` (aprobación + página Pendientes); migración 396.
- Revaluar: la valuación nueva lleva `previous_valuation_id`; Finanzas reversa ese asiento y asienta el
  nuevo (decisión «reversa + asiento»). `LOSS_INVENTORY_REVERSED` lo consume `LossInventoryReversedHandler`.
- Aprobación: `LossApprovalService` (MERMA.aprobar, segregación reportante ≠ aprobador, umbral 5 % ajustable →
  MERMA.aprobar_sobre_limite), descarga + valuación al costo vigente en la misma transacción, idempotente.
- Pruebas: `tests/integration/finance/test_sdlc_loss001_revaluation_and_reversal.py`,
  `tests/integration/losses/test_sdlc_loss001_producers.py`, `tests/integration/losses/test_sdlc_loss001_approval_flow.py`,
  ruta `losses_pending` en `test_every_losses_page_opens.py`.
- Decisiones a confirmar: (1) «5 % del stock» se leyó como cantidad/peso de la línea vs existencia AVAILABLE del
  producto en el almacén del expediente; (2) el aprobador debe tener también MERMA.inventario.aplicar y
  MERMA.valorizar; (3) ningún rol se sembró con MERMA.aprobar/aprobar_sobre_limite (sólo el dueño; se otorgan en
  Configuración); (4) costo = costo vigente de Costos/Precios; sin costo no se aprueba; (5) valuación usa el
  `product_id` como `reference_id` (exige UUIDv7).
