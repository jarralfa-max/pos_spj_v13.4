# Lote 16 — WhatsApp (rama `fix/lote-16`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-16.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-WA-006 | LISTO | `c12ce804`, `a73b18fa` |
| SDLC-WA-008 | LISTO | `325dff00`, `6cdb7eac` |
| SDLC-WA-012 | en curso | — |
| SDLC-WA-013 | pendiente | — |
| SDLC-WA-020 | pendiente | — |
| SDLC-WA-028 | ESPERA: depende de SDLC-WA-003 (bloqueado) | — |

- WA-006 hecho: despachador de salida en el ciclo de vida, reclamo exclusivo, webhook 500 + reentrega, lote completo, recordatorios retirados. Prueba: `whatsapp_service/tests/test_wa006_workers_and_webhook_retry.py` (8).
- WA-006 suite del canal: 851 passed, 13 failed (las 13 preexistentes de la línea base); la guarda sin-float se corrigió en `a73b18fa`. Fuera de alcance: estados sent/delivered/read y mensajes cortados por el limitador siguen sin persistirse (WA-019/WA-039).
- Decisiones a confirmar: recordatorios retirados (no activados); el canal no drena filas del outbox con `$.source` (las drena el ERP); la «bandeja reintentable» es la reentrega de Meta, no `whatsapp_inbox`.
- WA-008 hecho: MP y llave ERP por `SecretStore` (credenciales `wa_mp_access_token`/`wa_erp_api_key` de la instancia), sin lectura de `configuraciones.wa_*`. Prueba: `whatsapp_service/tests/test_wa008_channel_secrets_from_store.py` (5). Nadie lee tokens de `whatsapp_numeros` (las columnas siguen en el esquema). Pruebas que fijaban `configuraciones` como contrato reescritas (`test_secret_store.py`, `test_whatsapp_client_contract.py`). Canal: 13 fallas = línea base. `tests/test_wa_refactor.py` falla 12+3 por causas ajenas (`core` inexistente, tabla `wa_business_idempotency`, verify token sobre módulo duplicado).
- WA-008 a confirmar: enmascarado/rotación/estado viven en el `SecretReference` del almacén, no se duplican en `whatsapp_business_accounts`; el entorno sigue como respaldo sin instancia; no se purgaron columnas `meta_token`/`twilio_token`.
