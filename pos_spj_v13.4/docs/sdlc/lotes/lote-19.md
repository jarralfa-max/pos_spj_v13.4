# Lote 19 — Pedidos y repartos (rama `fix/lote-19`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-19.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ORD-007 | en curso | — |
| SDLC-ORD-008 | pendiente | — |
| SDLC-ORD-011 | pendiente | — |
| SDLC-ORD-009 | ESPERA: depende de SDLC-WA-003 (bloqueado) | — |
| SDLC-ORD-010 | Saltado: intent-borrador | — |

## SDLC-ORD-007

- Hecho (`b3f6699e`): API. PIN de 4 dígitos al despachar si el total > umbral de la sucursal (500 de fábrica, `orders_delivery_settings`); hash en `delivery_jobs.delivery_pin_hash`; PIN en el aviso de despacho. El servidor verifica el PIN; `pinVerified` del teléfono se ignora. `POST /delivery/mobile/locations` (idempotente, sólo en ruta, retención 30 días). Migración 422.
- Prueba: `tests/integration/logistics/test_driver_pwa_evidence_and_location.py` (8; fallaba al recolectar antes del arreglo).
- Falta: la PWA (geolocalización, PIN, envío periódico), la prueba `.mjs` y el campo del umbral en Pedidos → Configuración.

## SDLC-ORD-008

## SDLC-ORD-011

## Migraciones

## Resultados

## Preexistentes

## Decisiones a confirmar
