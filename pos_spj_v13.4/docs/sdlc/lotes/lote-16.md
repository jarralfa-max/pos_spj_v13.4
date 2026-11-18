# Lote 16 — WhatsApp (rama `fix/lote-16`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-16.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-WA-006 | LISTO | `c12ce804`, `a73b18fa` |
| SDLC-WA-008 | LISTO | `325dff00`, `6cdb7eac` |
| SDLC-WA-012 | LISTO | `39e6bd08` |
| SDLC-WA-013 | PARCIAL: sucursal LISTA; registro canónico y envío por número BLOQUEADOS | `7d29603d` |
| SDLC-WA-020 | LISTO (suites pendientes) | ver log |
| SDLC-WA-028 | ESPERA: depende de SDLC-WA-003 (bloqueado) | — |

- WA-006 hecho: despachador de salida en el ciclo de vida, reclamo exclusivo, webhook 500 + reentrega, lote completo, recordatorios retirados. Prueba: `whatsapp_service/tests/test_wa006_workers_and_webhook_retry.py` (8).
- WA-006 suite del canal: 851 passed, 13 failed (las 13 preexistentes de la línea base); la guarda sin-float se corrigió en `a73b18fa`. Fuera de alcance: estados sent/delivered/read y mensajes cortados por el limitador siguen sin persistirse (WA-019/WA-039).
- Decisiones a confirmar: recordatorios retirados (no activados); el canal no drena filas del outbox con `$.source` (las drena el ERP); la «bandeja reintentable» es la reentrega de Meta, no `whatsapp_inbox`.
- WA-008 hecho: MP y llave ERP por `SecretStore` (credenciales `wa_mp_access_token`/`wa_erp_api_key` de la instancia), sin lectura de `configuraciones.wa_*`. Prueba: `whatsapp_service/tests/test_wa008_channel_secrets_from_store.py` (5). Nadie lee tokens de `whatsapp_numeros` (las columnas siguen en el esquema). Pruebas que fijaban `configuraciones` como contrato reescritas (`test_secret_store.py`, `test_whatsapp_client_contract.py`). Canal: 13 fallas = línea base. `tests/test_wa_refactor.py` falla 12+3 por causas ajenas (`core` inexistente, tabla `wa_business_idempotency`, verify token sobre módulo duplicado).
- WA-008 a confirmar: enmascarado/rotación/estado viven en el `SecretReference` del almacén, no se duplican en `whatsapp_business_accounts`; el entorno sigue como respaldo sin instancia; no se purgaron columnas `meta_token`/`twilio_token`.
- WA-012 hecho: `backend/shared/phone.py` (E.164 único, 521=52), búsqueda exacta con empate → `AmbiguousCustomerPhoneError`, MP y ajustes comparan exacto. Prueba: `whatsapp_service/tests/test_wa012_customer_identity_exact_phone.py` (7). No hecho: el camino vivo aún no persiste `WhatsAppIdentity` (es del corte WA-019); los validadores E.164 del ERP (HR, notificaciones, caja) no se fusionaron (validan, no normalizan).
- WA-012 a confirmar: ante empate el canal responde «un asesor confirmará tu cuenta» y se detiene (no hay handoff automático); el mensaje es redacción del corrector.
- WA-012 suites: canal 864 passed / 13 línea base. `tests/test_wa_bridge.py` (29 errores «ERP database does not exist») y `tests/test_wa_refactor.py` fallan igual por causas previas ajenas.
- WA-013 hecho: sin `or 1`; pedido/cotización sin sucursal la pide; buscador por sucursal de la conversación. Prueba: `whatsapp_service/tests/test_wa013_no_invented_branch.py` (4).
- WA-013 BLOQUEADO: registro vivo → `whatsapp_channel_numbers` y envío por el número de la sucursal. Pregunta: ¿se corta el registro de números a la tabla canónica antes de que exista el alta (SDLC-WA-043)? Hoy no hay forma de darla de alta y el corte dejaría el webhook sin números.
- WA-020 hecho: 9 `int()` sobre ids retirados (incluye `sucursal_flow` y `delivery_router`, que la prueba de arquitectura también atrapa) y `DeliveryStatusRequest.venta_id` a `str`. Prueba: `whatsapp_service/tests/test_wa020_uuid_product_selection.py` (6). Quedan anotaciones `: int` en firmas (sólo pistas, sin conversión).
