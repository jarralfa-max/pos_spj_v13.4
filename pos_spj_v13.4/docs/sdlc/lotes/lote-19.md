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
- Hecho (`fcf3ef45`): PWA (`evidence.js` puro + `app.js`): PIN si `pinRequired`, posición al registrar la entrega (null sin permiso/señal), un punto por minuto mientras hay entregas en ruta por la cola offline, aviso si el servidor rechaza. Campo del umbral en Pedidos → Configuración.
- Pruebas: `tests/pwa/delivery_evidence.test.mjs` (7; **no corrida aquí: no hay node en la máquina**, la corre CI), `tests/integration/orders_delivery/test_delivery_settings_page.py` (+2).
- Estado: LISTO. Sin firma ni foto (el responsable eligió PIN). Validación en dispositivo real: SDLC-ORD-009.

## SDLC-ORD-008

- Seguía vigente: `notification_inbox_feed.py:37` conectaba sólo `mark_read`; `:55-58` ignoraba `datos`.
- Hecho (`cabbbcb8`): `notification_targets.py` (tipo + `datos` → ruta/página/registro; sólo `entrega_fallida` → «Entregas fallidas» por `delivery_job_id`, y `aviso_cliente_fallido` → «Todos los pedidos» por `order_id`). El feed marca leído y navega con `ApplicationWindow.navigate`; `OrdersDeliveryView.open_record` respeta el sidebar (permiso) y `WorklistPage.select_record` selecciona la fila (la página ya filtra por sucursal).
- Prueba: `tests/ui/shell/test_notification_deep_link.py` (6; fallaban las 6 antes).
- Estado: LISTO. Límite: si el registro no está en la primera página de resultados (50) o cambió de bandeja, se abre la página sin selección. Avisos del microservicio: SDLC-WA-005.

## SDLC-ORD-011

## Migraciones

## Resultados

## Preexistentes

## Decisiones a confirmar
