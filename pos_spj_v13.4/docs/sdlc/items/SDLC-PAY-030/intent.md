# SDLC-PAY-030 — Tesorería no tiene pantalla para registrar las liquidaciones del procesador de pagos

- **Prioridad:** P2
- **Nivel de riesgo:** T0
- **Origen:** decisión del responsable del 2026-12-01 sobre SDLC-PAY-018
- **Estado:** borrador (2026-12-01)
- **Depende de:** SDLC-PAY-018

## Problema
El asiento de la liquidación de Mercado Pago existe como caso de uso, pero ninguna pantalla lo llama. Nadie puede registrar en la operación diaria un depósito del procesador con su comisión e IVA, así que la cuenta 1115 nunca se liquida.

## Evidencia
Rutas relativas a `pos_spj_v13.4/`, medidas en la rama `fix/integracion-ronda-3` (commit `0e68c59d`).

- `backend/application/use_cases/finance/settle_processor_payout_use_case.py:84` — `SettleProcessorPayoutUseCase`.
- `git grep SettleProcessorPayoutUseCase`: sólo el propio caso de uso, su prueba `tests/integration/finance/test_processor_settlement.py` y la bitácora. Ningún llamador en `frontend/`.

## Impacto
Finanzas y tesorería: el saldo de la 1115 crece sin bajar, los estados financieros no muestran comisiones ni IVA acreditable de procesador, y el depósito puede registrarse a mano contra una cuenta incorrecta.

## Objetivo
- En Finanzas → Tesorería, una acción «Registrar liquidación» con: medio de cobro (Point, enlace de pago, QR), plazo de liberación, fecha, bruto, comisión real del reporte de Mercado Pago e IVA, cuenta bancaria destino.
- Muestra la comisión estimada con la tarifa configurada y la diferencia contra la real antes de confirmar.
- Dos permisos: `TESORERIA.liquidacion.registrar` (captura) y `TESORERIA.liquidacion.aprobar` (aprobación). Al capturarla queda pendiente; el asiento se contabiliza sólo al aprobarla, y el sistema impide que la misma persona capture y apruebe. Todo queda en la auditoría.

## Alcance
- **Incluye:** pantalla, presentador y su conexión a `FinanceCommandService`; pruebas que comprueban el asiento resultante.
- **No incluye:** importación automática del reporte y conciliación (SDLC-PAY-019).

## Restricciones
`CLAUDE.md`; sin SQL ni operaciones financieras desde widgets (la UI pasa por `FinanceCommandService`); `Decimal` en todo importe; componentes del sistema de diseño (`MessageDialog`, no `QMessageBox`).

## Trabajo previo relacionado
SDLC-PAY-004, SDLC-PAY-018, SDLC-PAY-019; memoria FIN-AUD (FinanceCommandService es el único camino de la UI a los comandos).

## Preguntas abiertas
- ~~¿Qué permiso y quién aprueba?~~ → respondida 2026-12-02: regla estricta (registrar/aprobar, personas distintas). Alternativa sólo si estorba en la operación: pedir otra persona únicamente cuando la comisión real difiera de la estimada en más de un umbral configurable, con la autoaprobación marcada en la auditoría.
