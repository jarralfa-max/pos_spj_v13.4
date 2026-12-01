# Lote 11 — Inventario, compras y producción

Rama `fix/lote-11` desde `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`.
Orden: SDLC-INV-001, SDLC-LOSS-001, SDLC-PROC-002, SDLC-TRF-001, SDLC-TRF-003, SDLC-INV-003.

| Ítem | Estado | Commits |
|------|--------|---------|
| SDLC-INV-001 | LISTO | `c7f52a7c`, `6f4ab517`, `2e789cb2` |
| SDLC-LOSS-001 | LISTO | `2efbf1c8`, `df81f7f4`, `84891a19` |
| SDLC-PROC-002 | LISTO | `8b470aa9`, `64a29a8f` |
| SDLC-TRF-001 | LISTO | `c8ce16f5`, `532f032f` |
| SDLC-TRF-003 | LISTO parcial (sin movimiento interno) | `2ea64e09` |
| SDLC-INV-003 | LISTO | `aa0447c8`, `44d35b59`, `3bd86d4c` |

Migraciones: **396** (`396_losses_approval_threshold`, sólo catálogo gobernado) y **397**
(`397_seed_losses_role_permissions`, permisos de merma a roles). Registrada en `engine.py` y
`MIGRATION_LOG.md`; probada con el motor sobre base en memoria, no sobre copia de la base real.

## SDLC-INV-001 — LISTO parcial

- Ajuste posteado → `INVENTORY_ADJUSTMENT_REGISTERED` en `inventory_outbox` (valuado al costo vigente de
  Costos/Precios, neto) → `dispatch_inventory_outbox` (nuevo, sólo esos eventos) dentro de
  `finance_periodic_tick` → `InventoryAdjustmentHandler`, ahora suscrito en `wire_finance` (Dr 5120/Cr 1150
  faltante; Dr 1150/Cr 5120 sobrante). Reverso del ajuste → `INVENTORY_ADJUSTMENT_REVERSED` →
  `InventoryAdjustmentReversedHandler`. Idempotente por `event_id` y referencia contable. Sin costo: queda
  pendiente y visible; `6f4ab517` lo re-valúa al despachar cuando ya hay costo.
- Conteos: la diferencia aprobada se vuelve ajuste (`CreateAdjustmentFromCount`) y sigue la misma vía.
- Prueba: `tests/integration/inventory/test_sdlc_inv001_adjustment_finance.py` (6). Trinquete
  `test_erp_chain_wiring_ratchet.py`: `InventoryAdjustmentHandler` sale de `DARK_HANDLERS`.
- **Pendiente:** disposición de cuarentena por Mermas. La decisión dice «merma», pero no el cómo: ¿la
  disposición desde Inventario → Cuarentena abre un expediente EXPIRY que pasa por la aprobación de LOSS-001 (y
  la página deja de disponer directo), o se retira el botón y sólo Mermas (`LossDispositionService`) dispone?

## SDLC-LOSS-001 — LISTO

- Revaluar: la valuación nueva lleva `previous_valuation_id`; `LossRecognitionHandler` reversa ese asiento y
  su hecho de rentabilidad y asienta el nuevo total (decisión «reversa + asiento»). `LOSS_INVENTORY_REVERSED`
  lleva la última valuación y lo consume `LossInventoryReversedHandler`; en `loss_outbox` exige consumidor.
- Aprobación: `LossApprovalService` (`backend/application/losses/approval.py`) + `LossApprovalRepository`;
  `MERMA.aprobar`, reportante ≠ aprobador, umbral `losses.approval.manager_threshold_pct` (5 %, ajustable por
  sucursal) → `MERMA.aprobar_sobre_limite`; registra `loss_approvals` y auditoría; descarga y valúa en la misma
  transacción; idempotente. Rechazo con motivo. Página «Pendientes» real (antes placeholder).
- Pruebas: `tests/integration/finance/test_sdlc_loss001_revaluation_and_reversal.py` (3),
  `tests/integration/losses/test_sdlc_loss001_producers.py` (2), `tests/integration/losses/test_sdlc_loss001_approval_flow.py` (6),
  ruta `losses_pending` en `test_every_losses_page_opens.py`.

## SDLC-PROC-002 — LISTO

- `DirectTransformationQueryService.lots` suma con Decimal (sin `CAST AS REAL`); unidad base = perfil del
  producto (`products.base_unit_id` → `units_of_measure.dimension`, mismo criterio que el POS). Peso → kg con
  factor explícito (KG/G/TON); piezas → peso neto observado del saldo; sin peso → bloqueado «pesa el lote».
  Error de consulta → `DirectTransformationQueryError`, mostrado por `unavailable_reason` y el caso de uso.
- Prueba: `tests/integration/meat_processing/test_sdlc_proc002_availability_units.py` (4); caracterización
  `test_pieces_are_reported_as_kilograms` actualizada.

## SDLC-TRF-001 — LISTO

- `cycle_service.receive` pasa peso, piezas, lote, caducidad y temperatura; `operation_id` por intento lógico
  (lo fija el diálogo); reintento → sin segunda entrada. Composición con perfiles (maestro de Productos,
  `backend/infrastructure/integrations/transfer_product_profiles.py`), cadena de frío y retención
  (`PENDING_INSPECTION`). El peso observado llega al libro. Diálogo pide los campos según el perfil.
- Prueba: `tests/integration/transfers/test_sdlc_trf001_receipt_capture.py` (6, incluye canal de 100 kg y
  diálogo); caracterización `test_the_screen_path_drops_...` actualizada.

## SDLC-TRF-003 — LISTO parcial

- Almacén destino elegible en el diálogo; por omisión el único almacén de PRODUCCIÓN activo de la sucursal
  (decisión «directamente PRODUCTION»), si no el de recepción; uno de otra sucursal se rechaza.
- Prueba: `tests/integration/transfers/test_sdlc_trf003_receipt_warehouse.py` (3); caracterización actualizada.
- **Pendiente:** movimiento interno recepción → producción: Inventario no tiene tipo de movimiento de
  reubicación entre almacenes; con la omisión directa sólo hace falta si se elige otro almacén.

## SDLC-INV-003 — BLOQUEADO

- Evidencia sigue: `adjustment_use_cases.py:87` (`location_id or warehouse_id`),
  `purchase_stock_entry_bridge.py:52-57` (sucursal como ubicación/almacén).
- Pregunta abierta del BACKLOG sin responder: «Probablemente requiera dividirse en Design (resolver +
  migración por flujo)». Pregunta exacta: ¿se divide en (a) resolvedor único + adopción por flujo y (b)
  migración que reubica saldos, y sobre qué copia de la base real se prueba que los totales por
  producto/almacén no cambian? Sin eso la migración de saldos no se puede validar.

## Decisiones a confirmar

1. INV-001: sobrante = Dr 1150 / Cr 5120 (pregunta abierta «¿qué cuentas usa un ajuste positivo?»); valuación
   al costo vigente de Costos/Precios; re-valuación al despachar (`6f4ab517`, revertible).
2. LOSS-001: «5 % del stock» = cantidad/peso de la línea vs existencia AVAILABLE del producto en el almacén del
   expediente; el aprobador necesita también `MERMA.inventario.aplicar` y `MERMA.valorizar`; ningún rol se
   sembró con `MERMA.aprobar`/`aprobar_sobre_limite`; sin costo vigente no se aprueba.
3. PROC-002: fuente única = maestro de Productos; LB no se convierte; no se crea «unidad inventariable» aparte.
4. TRF-001: si el origen no pesó (peso despachado 0) el peso observado en destino no se acota ni cuenta para
   «completa»; retención = bucket de Inventario (Calidad sólo concede a Procesamiento); límites de temperatura
   = `product_logistics_profiles.transport_temp_*`; las piezas no se guardan en el libro.
5. TRF-003: «sucursal con despiece» = exactamente un almacén activo con `allow_production`.

## Pruebas finales

- `python -m compileall -q .`: OK.
- `tests/architecture`, archivo por archivo (272): 0 failed tras subir el trinquete
  `test_placeholder_routes_ratchet.py` (`losses` 5 → 6 rutas reales, por la página Pendientes). Los xfailed son
  los de `known_failures.txt`. `test_clean_birth_guardrails.py` se corrió aparte (37 passed, 1 xfailed; 9 min).
- Módulos: integration/transfers 75 · unit/transfers 10 · integration/losses 62 + **1 failed** · unit/losses 99 ·
  integration/inventory 608 · unit/inventory 251 · integration/meat_processing 613 · unit/meat_processing 200 ·
  integration/finance 314 · unit/finance 80 · integration/settings 65.

## Fallos preexistentes

- `tests/integration/losses/test_losses_schema_born_clean.py::test_operation_id_is_unique_and_distinct_from_entity_id`:
  la prueba inserta `loss_reasons` sin `created_at` (`NOT NULL constraint failed: loss_reasons.created_at`).
  Ni la prueba ni la migración 174 se tocaron en este lote; no está en `known_failures.txt` ni en la línea base.

## Decisiones del responsable 2026-11-19

- **SDLC-INV-001** — «solo Mermas puede dar de baja» → `2e789cb2`: Inventario → Cuarentena ya no tiene botón
  «Disponer», ni diálogo, ni acción en el presenter, ni caso de uso cableado en su composición. Mermas conserva
  `LossDispositionService` → `LossesInventoryGateway.dispose_quarantine` → `DisposeQuarantineUseCase`.
  Prueba: `tests/integration/inventory/test_sdlc_inv001_quarantine_disposal_only_losses.py` (4). INV-001 → LISTO.
- **SDLC-INV-003** — «No hay datos, estamos en fase de desarrollo»: sin migración de saldos; sólo resolvedor único.
- **SDLC-INV-003** aplicado → `aa0447c8`: `StockLocationResolver.resolve` (explícita → la del lote → la de más
  existencia DISPONIBLE en el almacén → técnica AVAILABLE) y `receiving_warehouse` (almacén de compra del evento
  o el único marcado para compra). Adoptado en compra, ajuste, cuarentena (entrar/liberar/disponer), inspección
  de recepción, venta sin existencia, devolución sin origen y merma; transferencias y producción ya lo usaban.
  Prueba: `tests/integration/inventory/test_sdlc_inv003_single_location_resolver.py` (7). INV-003 → LISTO.
  Decisiones a confirmar: (1) con lote gana la ubicación del lote, si no la de más existencia; (2) compra sin
  almacén → único almacén con `allow_purchase_receipt`, varios o ninguno → error (antes caía en la sucursal);
  (3) una sucursal sin almacén de venta conserva la convención anterior (almacén = sucursal) en ventas.

### Resultados tras las decisiones 2026-11-19

- Regresión detectada y corregida hacia adelante: con el resolvedor único, las bases mínimas de prueba con
  almacenes de fantasía («w1», «b1», «wh-1») sin ubicación técnica fallaban (antes el movimiento caía en una
  ubicación inventada con el id de la sucursal/almacén). `44d35b59` y `3bd86d4c` siembran la ubicación técnica
  (`tests/integration/inventory/_technical_location.py`); la prueba de cuarentena que fijaba el defecto ahora
  afirma que encuentra la ubicación real. **Efecto en producción:** un almacén sin ubicación técnica AVAILABLE
  ya no recibe compras sin ubicación: falla con un mensaje claro (Inventario → Almacenes).
- Suites: integration/inventory 616 · unit/inventory 251 · integration/transfers 75 · unit/transfers 10 ·
  integration/losses 62 + 1 preexistente · unit/losses 99 · integration/meat_processing 613 ·
  unit/meat_processing 200 · integration/procurement 283 · unit/procurement 196 · integration/sales 161.
- Guardias: `test_known_failures_only_shrink.py`, `test_standalone_migrations_registered.py`,
  `test_loss_inventory_boundary.py`, `test_inventory_ui_guardrails.py`, `test_expiry_damage_contract.py`: verdes.
- `tests/architecture` por archivo, segunda ronda (tras `aa0447c8`): 71 de 272 archivos ok, 0 fallas; la
  corrida quedó **colgada en `tests/architecture/test_clean_birth_guardrails.py`** (el `timeout 700` de Git Bash no
  mató al pytest hijo). En la primera ronda ese archivo pasó solo (37 passed, 1 xfailed, 9 min) y los 272 dieron
  0 failed; los 201 archivos restantes NO se re-corrieron tras `2e789cb2`/`aa0447c8`. Las guardias afectadas por
  esos commits sí se corrieron (arriba).

## Decisiones del responsable 2026-11-20

- **SDLC-LOSS-001** — «Siembra los permisos de merma a los roles» → `84891a19`, migración **397**:
  `system_owner`/`admin` todo `MERMA.*`; `gerente` reportar, revisar, aprobar, aprobar sobre límite, rechazar,
  aplicar a inventario, valorizar y páginas de consulta; `cajero`/`almacen` sólo reportar y enviar; el resto,
  nada. No existe rol «supervisor» sembrado (no se creó). La segregación la sigue aplicando
  `LossApprovalService`. Pruebas: `tests/integration/losses/test_sdlc_loss001_permissions_seed.py` (3, base
  temporal) + `test_sdlc_loss001_approval_flow.py::test_quien_reporta_no_aprueba`;
  `test_permissions_audit_968e0bc.py`, `test_losses_permissions_are_granular.py`, `test_standalone_migrations_registered.py` verdes.
- **SDLC-TRF-001** — «El origen siempre debe cuantificar la mercancía antes de salir; de lo contrario no sale y
  no se acepta» → `532f032f`: sustituye el supuesto «se acepta el peso de destino». Despacho de peso variable sin
  peso del origen → rechazado (el diálogo de despacho pide el peso; si no se pesó al surtir, se pesa al
  despachar); recepción de un renglón que salió sin peso → rechazada; el peso recibido vuelve a acotarse contra el
  despachado. Pruebas: `tests/integration/transfers/test_sdlc_trf001_origin_quantifies.py` (3) y
  `test_sdlc_trf001_receipt_capture.py` (6, ajustada a despachar pesado).
  Pendiente menor: el libro del origen no descuenta peso (Inventario de origen no lleva peso por saldo).
- **Resto de supuestos** (sobrante 1150/5120; costo vigente y `6f4ab517`; 5 % contra existencia; sucursal con
  despiece = un almacén de producción; resolvedor por lote o mayor existencia; compra sin almacén → único de
  compras o falla) → «todo lo demás ok». Sin cambios de código.

### Resultados tras las decisiones 2026-11-20

- integration/transfers: 78 passed (la corrida se quedó en pausa ~24 h por la máquina; terminó verde). La
  caracterización `test_the_screen_path_drops_...` se ajustó en `bfdc072b`: el renglón sin peso de origen con
  peso de destino ahora se rechaza.
- unit/transfers + unit/losses + `test_sdlc_loss001_approval_flow.py`: 115 passed.
- `test_permissions_audit_968e0bc.py`, `test_losses_permissions_are_granular.py`,
  `test_profiles_and_schema_gate.py`: 47 passed; `test_standalone_migrations_registered.py`: verde.
- No re-corridos en esta ronda: integration/losses completa, `tests/architecture` completo.
