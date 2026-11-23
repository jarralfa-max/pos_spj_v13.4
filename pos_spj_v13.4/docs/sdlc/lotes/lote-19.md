# Lote 19 — Pedidos y repartos (rama `fix/lote-19`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-19.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ORD-007 | LISTO | `b3f6699e`, `fcf3ef45`, `6352e812`, `64e57cf2` |
| SDLC-ORD-008 | LISTO | `cabbbcb8` |
| SDLC-ORD-011 | LISTO (desbloqueado por el responsable el 2026-11-21) | `cc632304`, `5b39fb4f`, `cddeccc5` |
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

## SDLC-ORD-011 — LISTO (desbloqueado 2026-11-21)

- `cc632304`:
  - Dominio: `BranchNotificationSettings` (en `notification_policy.py`); la tabla fija pasa a ser el valor de fábrica. Cada sucursal puede apagar o redactar los avisos al cliente «en camino», «entregado» y «no entregado» (plantilla sólo con `{order_number}`, vacía = fábrica, máx. 500) y apagar las alertas internas «entrega fallida» y «aviso al cliente no entregado».
  - Caso de uso `UpdateDeliveryNotificationSettingsUseCase` (`DELIVERY.notificacion.gestionar`), con auditoría; se guarda en `orders_delivery_settings`.
  - Destinatarios: `OrdersDeliveryInternalNotifier.notify_permission_holders` resuelve con `PermissionQueryService` quién tiene `DELIVERY.alertas.ver` EN la sucursal (rol con ámbito, excepciones por usuario y sucursal). Lo usan la entrega fallida y el aviso al cliente agotado; ya no se usan los roles `("admin", "gerente")`.
  - Migración 423: `DELIVERY.alertas.ver` a `system_owner`, `admin` y `gerente`.
- `5b39fb4f`: sección «Avisos de esta sucursal» en Pedidos → Configuración.
- Pruebas:
  - `tests/integration/orders_delivery/test_notification_settings_by_branch.py` (10; fallaba al recolectar). Cubre que el gerente con el permiso en la sucursal recibe y el de otra sucursal no, que el texto de rol sin permiso no recibe, y los ajustes por sucursal.
  - `test_delivery_settings_page.py` (+2, fallaban).
  - Se ajustó `test_orders_delivery_notice_retry.py::test_agotado_queda_visible_para_la_sucursal`: fijaba el destinatario por texto de rol y ahora siembra el permiso.

### Bloqueo original (respondido el 2026-11-21)

- Sigue vigente: `notification_policy.py:10-27,38-41` (plantillas y eventos fijos), `dispatch_use_cases.py` (`notify_roles(roles=("admin", "gerente"))` en la entrega fallida) y también `orders_delivery_notice_outbox.py` `_alert_branch` (mismos roles fijos para el aviso al cliente agotado).
- Causa: la pregunta del intent («¿El negocio necesita ajustar los avisos de Pedidos por sucursal?») no tiene respuesta (BACKLOG, preguntas abiertas de Pedidos). La parte común a las dos ramas (roles fijos → permiso) tampoco se puede hacer sin suponer: el intent pide «alinear con SDLC-INV-008», pero INV-008 decidió «responsables por almacén», no un permiso, y no hay decisión sobre qué permiso de Pedidos define al destinatario.
- Preguntas para el responsable: (1) ¿ajuste por sucursal sí o no? (2) Si no, ¿qué recibe la alerta de entrega fallida: quien tenga `DELIVERY.alertas.ver` en esa sucursal, o responsables de la sucursal como en INV-008?
- Nota: `orders_delivery_settings` (migración 422) ya es clave/valor por sucursal y serviría para la configuración si se aprueba.

## Migraciones

- 422 `422_delivery_proof_and_driver_location` (registrada en `engine.py` y en `MIGRATION_LOG.md`): `delivery_jobs.delivery_pin_hash`, `delivery_driver_locations`, `orders_delivery_settings`. Probada dos veces sobre una copia de la base real en el scratchpad (integridad ok, sin violaciones de FK). Sin carril PostgreSQL (Pedidos no se replica al central).
- 423 `423_delivery_alerts_permission_grant` (registrada en `engine.py` y en `MIGRATION_LOG.md`): concede `DELIVERY.alertas.ver` a `system_owner`, `admin` y `gerente`, y respeta una revocación existente. En la copia de la base real ningún rol lo tenía antes; después lo tienen los tres. Integridad ok. 424 sin usar.

## Resultados (2026-11-20, desde `pos_spj_v13.4/`)

- `python -m compileall -q backend frontend`: ok.
- `tests/unit/test_orders_delivery_*.py tests/integration/test_orders_delivery_*.py tests/integration/orders_delivery tests/integration/logistics`: 762 passed, 5 failed. Dos eran míos (`test_delivery_records.py`, etiquetas de las acciones de auditoría nuevas), corregidos en `6352e812` (77 passed al re-correr). Los otros 3 son preexistentes (abajo).
- `tests/ui/shell`: 126 passed.
- Guardias: `test_orders_delivery_permissions_are_granular`, `test_orders_single_pipeline_ratchet`, `test_erp_chain_wiring_ratchet`, `test_known_failures_only_shrink`, `test_standalone_migrations_registered`, `test_no_monetary_real_schema`, `test_no_monetary_float`, `test_web_and_documents_use_juanis_tokens`: 35 passed.
- `tests/pwa/delivery_evidence.test.mjs`: **no corrida** (no hay node aquí; la corre CI con `node --test tests/pwa/*.test.mjs`).
- No corridas (se cuelgan en esta máquina, quedan para CI): `test_clean_birth_guardrails.py`, `test_no_schema_changes_outside_migrations.py`, `test_uuidv7_cutover_protection.py`.

## Resultados ronda 2 (2026-11-22, SDLC-ORD-011; corridas en primer plano por partes)

- `tests/unit/test_orders_delivery_*.py tests/integration/orders_delivery`: 522 passed.
- `tests/integration/test_orders_delivery_*.py` (26 archivos, en dos partes): 106 + 75 passed.
- `tests/integration/logistics/test_driver_pwa_*.py`, `tests/ui/shell`, `test_orders_delivery_permissions_are_granular`, `test_known_failures_only_shrink`, `test_standalone_migrations_registered`: 152 passed.
- `test_orders_single_pipeline_ratchet`, `test_no_monetary_float`, `test_no_monetary_real_schema`: 11 passed.
- `test_permission_codes_contract`, `test_permission_catalog_matches_menu_modules`: 15 passed. `python -m compileall -q backend frontend`: ok.
- `test_erp_chain_wiring_ratchet.py`: hoy pasa del tope de 170 s en primer plano sin terminar; lo detuve. En la ronda 1 pasó dentro de las guardias. Queda para CI.

## Preexistentes (no tocan este lote)

- `tests/integration/logistics/test_container_labels_qr_20261017.py::test_preview_decodes_with_the_same_reader_the_phone_uses` y `::test_pwa_loads_without_javascript_errors_in_an_old_browser`: QtWebEngine en subproceso agota el tiempo (TIMEOUT / 120 s). Es la PWA de logística, no la de reparto.
- `tests/integration/logistics/test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them`: la clave muerta `app_version` aparece en `backend/infrastructure/central/sync_inbox_repository.py`, archivo que este lote no toca.
- Ninguna está en `tests/known_failures.txt`; no se agregaron.

## Decisiones del responsable 2026-11-21

- SDLC-ORD-011 · ¿Se ajustan los avisos de Pedidos por sucursal? → «Sí». Aplicado en `cc632304` y `5b39fb4f`. Prueba: `test_notification_settings_by_branch.py`, `test_delivery_settings_page.py`.
- SDLC-ORD-011 · ¿Quién recibe la alerta de entrega fallida? → «Quien tenga el permiso `DELIVERY.alertas.ver` en esa sucursal». Aplicado en `cc632304` (notificador) y la migración 423 (otorgamiento). Prueba: `TestRecipientsByPermission` (4).
- SDLC-ORD-007 · Supuestos 1, 2, 3, 5 y 6 de la lista de abajo → «confirmados». No llevan código; sólo quedan registrados.

## Decisiones a confirmar (nuevas, SDLC-ORD-011)

- A. Editar los avisos exige `DELIVERY.notificacion.gestionar`, código que ya existía. No se sembró a `gerente`: hoy sólo lo tienen los roles de acceso total. Es otorgable desde la matriz.
- B. Si una sucursal apaga el aviso «en camino», no se emite PIN de entrega, porque el cliente no lo recibiría. Es la misma regla que para un pedido sin teléfono.
- C. Un rol de acceso total (`admin`, `system_owner`) tiene el permiso en todas las sucursales, así que recibe las alertas de todas.
- D. La alerta de «diferencia en liquidación» sigue en la política, pero no aparece en la pantalla porque nada la emite hoy.
- E. `OrdersDeliveryInternalNotifier.notify_roles` queda sin llamadores en producción; sólo lo usan sus pruebas. Es candidato a borrarse.

## Decisiones a confirmar (ronda 1; 1, 2, 3, 5 y 6 ya confirmadas el 2026-11-21)

1. «Monto» del PIN = total del pedido (`totals.grand_total`), no el efectivo a cobrar; estrictamente mayor al umbral; umbral por sucursal.
2. El PIN se emite al **despachar** y llega al cliente en el aviso de WhatsApp «va en camino». Si el pedido no tiene teléfono no se emite (el cliente no podría recibirlo) y la entrega no lo exige.
3. Sin límite de intentos de PIN equivocado y sin «forzar entrega» de un gerente si el aviso nunca llegó: hoy el repartidor registra entrega fallida.
4. El PIN en claro queda en `whatsapp_outbox` (lo necesita el reintento); en `delivery_jobs` sólo el hash.
5. Ubicación: un punto por minuto, sólo mientras el repartidor tiene un job en DISPATCHED/IN_TRANSIT/ARRIVED/DELIVERY_ATTEMPT/RETURNING; retención 30 días (constantes en `DriverLocationPolicy`, no configurables). Un punto que llega tarde (offline) después de terminar la ruta se rechaza y se pierde.
6. Reportar ubicación usa el permiso `DELIVERY.entrega.ver` (el mismo que «Salir a ruta»); no se creó un permiso nuevo.
7. Firma y foto siguen sin construirse (el responsable eligió PIN).

## Candidatos a backlog (fuera de alcance)

- La PWA manda como motivo de falla el texto libre de `window.prompt`, pero el dominio exige el catálogo `FailureReason` (`CUSTOMER_NOT_HOME`…): «Reportar problema» siempre se rechaza.
- La PWA guarda en IndexedDB todos los comandos sincronizados (ahora también los puntos de ubicación) y nunca los purga.
- El deep-link sólo encuentra el registro si está en la primera página (50) de su bandeja.
