# SDLC-SEC-008 — Hechos derivados de una venta POS que no nombran la venta de origen

- **Prioridad:** P2
- **Nivel de riesgo:** T0
- **Origen:** regla del responsable del 2026-12-02 sobre SDLC-SEC-003: un movimiento de otra área se acepta desde una estación sólo si es consecuencia de una operación permitida y trae el identificador de esa operación; «así las cajas no mandan sus asientos a cuarentena».
- **Estado:** aprobado (2026-12-02, Alfred — consecuencia directa de la regla de SDLC-SEC-003)
- **Depende de:** SDLC-SEC-003

## Problema
Con SDLC-SEC-003, el central manda a cuarentena todo hecho de otra área que no trae su operación de origen. Varios hechos que una caja POS genera al vender no nombran la venta, así que en la operación normal irían a cuarentena aunque sean legítimos.

## Evidencia
Rutas medidas en la rama `fix/integracion-ronda-3`.

- `pos_spj_v13.4/docs/sdlc/lotes/integracion-ronda-3.md:102` y `:135`: lista de hechos sin referencia que van a cuarentena desde POS.
- `pos_spj_v13.4/backend/application/services/finance/posting_engine.py:277`: `FISCAL_PERIOD_OPENED` se publica al asentar la primera venta del mes; su payload no nombra la venta.
- Obligaciones comerciales de la venta de vales prepagados (`obligation_id`/`source_instrument_id`, sin venta).
- Asientos de cupones/recompensas con `source_module` `commercial_instruments`/`loyalty`.
- Reservas de inventario `RECONSTRUCTION`, sin tipo de documento mapeado.
- `pos_spj_v13.4/backend/domain/sync/station_capabilities.py:136-166`: el central toma el origen de `source_document_id` / `document_module` / `source_document_type`.

## Impacto
Si SDLC-SEC-003 se libera sin esto, ventas normales (primera venta del mes, venta de vales, canje de cupones o puntos, venta con reconstrucción) dejan hechos en cuarentena y avisos falsos al administrador.

## Objetivo
- Cada uno de esos productores publica el tipo y el id de la venta que lo originó, con las mismas claves que ya lee el central.
- Desde una caja POS, ninguno de esos hechos va a cuarentena cuando nace de una venta; uno suelto (sin venta) sigue yendo a cuarentena, como fija la regla.

## Alcance
- **Incluye:** los cuatro productores listados; pruebas que generan cada hecho desde una venta y comprueban que el central lo acepta, y otra que lo genera suelto y comprueba la cuarentena.
- **No incluye:** cambiar la regla de capacidades; el permiso del usuario (SDLC-SEC-007).

## Restricciones
`CLAUDE.md`; no inventar un origen cuando no lo hay; asientos balanceados; UUIDv7 con `backend/shared/ids.py`.

## Trabajo previo relacionado
SDLC-SEC-003 (`fix/integracion-ronda-3`), SDLC-SEC-007.

## Preguntas abiertas
- Ninguna. Orden de liberación: SDLC-SEC-003 se libera junto con este ítem (o después de él), para que las cajas no generen cuarentenas falsas.
