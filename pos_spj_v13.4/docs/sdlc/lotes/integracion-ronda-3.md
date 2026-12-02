# Integración ronda 3 (rama `fix/integracion-ronda-3`, base `255511cc`)

Bitácora viva: se actualiza tras cada paso (puede cortarse por límites de uso).

## Fase A — merges

| Orden | Rama | Commit de merge | Conflictos | Verificación |
|---|---|---|---|---|
| 1 | `fix/lote-20` | (ver `git log`) | ninguno | compileall ok; registro+known_failures ok; focales sync/central/HYB-004: verdes (corrida conjunta con lote 24) |
| 2 | `fix/lote-24` | (ver `git log`) | ninguno | corrida conjunta 20+24: 604 passed (sync, central_sync, security unit+integration, transfers, auth única, guardias) |
| 3 | `fix/lote-21` | (ver `git log`) | ninguno | ERP: 31 passed (WA-009/003/029/038, arranque). `whatsapp_service/tests`: 903 passed, 13 failed (= línea base) |
| 4 | `fix/lote-22` | `68b20927` | `engine.py` (440–442 vs 450), `MIGRATION_LOG.md` (440–442 vs 450) | ambos lados en orden numérico; log: cada entrada una vez. `tests/unit/assets` + persistencia + composición + guardias `test_asset*` + `test_text_pk_not_null`: 407 passed |
| 5 | `fix/lote-23` | `0f1c542c` | `engine.py` (440–450 vs 460–461), `backend/api/main.py` (rutas del canal WA vs webhook de pagos) | registro 440, 441, 442, 450, 460, 461; `main.py` importa y monta las dos rutas. Pagos, ventas con pago electrónico, depósito, webhook, WA-003 y espejo del procesador: 217 passed |

Nota de entorno: `PYTHONPATH` con rutas `/c/...` desde Git Bash no lo entiende Python en Windows y carga `whatsapp_service` del repo principal; se usó `C:/...`. La primera corrida de WA se repitió por eso.

### Detectores de pérdida (tras los 5 merges)

- Líneas agregadas por cada rama ausentes en HEAD: sólo `BACKLOG.md`, y son líneas que la propia base (`69197821`/`255511cc`) cambió después del punto de partida de los lotes (`f1ec7503`); no son pérdidas.
- `self.X`: `orders_delivery_whatsapp_client.py:self._client` y `asset_detail_page.py:self._form` faltan en HEAD porque los quitaron a propósito los lotes 21 y 22 (el detector compara contra las otras ramas, que traen la versión de la base). Sin pérdida.
- Nombres sin definir nuevos (F821) en los archivos tocados por los 5 lotes: 0.
- Conflictos resueltos sin tomar un lado entero (registro, log y `main.py`).

### Migraciones (motor oficial, bases temporales, `foreign_keys=ON`)

| Base | Resultado |
|---|---|
| Migrada con el árbol de `255511cc` | 358 versiones, 1683 objetos, `foreign_key_check` vacío, `integrity_check` ok |
| La anterior + motor de HEAD | corren 440, 441, 442, 450, 460, 461; 364 versiones, 1715 objetos, sha `1f9e931de397`; FK vacío, integridad ok |
| Nueva con el motor de HEAD | 364 versiones, 1715 objetos, mismo sha `1f9e931de397`; FK vacío, integridad ok |
| Segunda corrida sobre la nueva | 0 migraciones, mismo sha |

## Fase B — decisiones del 2026-12-01

| Ítem | Estado | Commit | Prueba | Notas |
|---|---|---|---|---|
| SDLC-WA-034 | LISTO | `bc7ee1f8` | `tests/integration/test_wa034_privacy_notice_registration.py` (6), `whatsapp_service/tests/test_wa034_privacy_notice_flow.py` (5); WA 908 passed/13 failed (lÃ­nea base); ConfiguraciÃ³n/empresa 255 passed | MigraciÃ³n 480. Rutas nuevas `GET /api/v1/clientes/aviso-privacidad` y `POST /api/v1/clientes/registro` (antes no existÃ­an). Datos pedidos: nombre y direcciÃ³n (respuesta del intent). VersiÃ³n y vigencia en `backend/domain/customer_privacy/privacy_notice.py`; razÃ³n social = `company_profiles.legal_name`, enlace = `company_profiles.privacy_notice_url` (nuevo campo en el diÃ¡logo de Empresa). La versiÃ³n queda en `evidence_reference` del consentimiento (`AP-WA-v1|vigente desde 2026-12-01|whatsapp:+â€¦`). `create_cliente_minimo` sigue en el bridge (lo usa su prueba legacy) pero el registro ya no lo llama. Alta y consentimiento son dos unidades de trabajo: un fallo entre ambas se repara reintentando con el mismo `operation_id` (idempotente). |
| SDLC-WA-035 | LISTO (con una pregunta de forma) | `052faed5` | `tests/integration/test_wa035_marketing_opt_out.py` (3), `whatsapp_service/tests/test_wa035_marketing_opt_out.py` (23); WA 931 passed/13 failed (lÃ­nea base); Privacidad unit+integraciÃ³n + WA-003/034/035: 101 passed | MigraciÃ³n 481. CatÃ¡logo en `whatsapp_service/domain/whatsapp/marketing_consent.py` (frases exactas, tipos transaccionales y de marketing; tipo desconocido = marketing). La baja retira `MARKETING` (no `WHATSAPP`) con `OptOutConsentUseCase` (nuevo: retira el vigente o deja la negativa con `CustomerConsent.decline`, idempotente, auditado). `send_*` aceptan `category` (por omisiÃ³n TRANSACTIONAL, asÃ­ que nada de lo existente cambia); MARKETING consulta `GET /api/v1/clientes/promociones/estado` y ante error no envÃ­a. El chequeo previo cierra el bridge (antes quedaba abierto por envÃ­o). El resolvedor canÃ³nico usa la misma regla exacta (antes Â«bajaÂ» por subcadena). **Pregunta:** el texto Â«Dejar de recibir promocionesÂ» (28) excede el lÃ­mite de 20 caracteres de un botÃ³n de respuesta de WhatsApp; hoy se reconoce el id `promo_baja` y el texto tecleado, pero no se adjunta el botÃ³n a los mensajes de marketing hasta decidir la etiqueta corta (p. ej. Â«No mÃ¡s promocionesÂ»). |
| SDLC-PAY-004 â†’ SDLC-PAY-018 | LISTO | `0e68c59d` | `tests/integration/finance/test_processor_settlement.py` (7); finanzas unit+integraciÃ³n + settings + guardias de finanzas/dinero: 754 passed, 1 xfailed | MigraciÃ³n 482. **Evidencia PAY-004**: la venta (`sale_completed_handler.py:116-119`), la devoluciÃ³n (`sale_returned_handler.py:111`) y la compra con MP (`procurement_immediate_payment_bridge.py:64`) ya asientan en el espejo de la cuenta de procesadores (1115) desde `4fb14341`; ningÃºn otro manejador asienta CARD/PAYMENT_PROCESSOR. Datos: `ReclassifyProcessorClearingUseCase` traslada los renglones viejos de la 1120 (identificados por la descripciÃ³n de los manejadores anteriores) con un ajuste balanceado por sucursal/moneda; en desarrollo no hay datos y no asienta nada; probado con un cobro simulado con el manejador anterior. **PAY-018**: `SettleProcessorPayoutUseCase` (Debe 6140 / Debe 1170 / Debe 1110 neto / Haber 1115 bruto), perfil `PROCESSOR_SETTLEMENT`, tarifa `payments.processor_fee_percent/_fixed/_vat_percent` (omisiÃ³n 0/0/16: sin tarifa exige la comisiÃ³n conocida, no la inventa), comisiÃ³n conocida vs estimada guardada en el movimiento. Rastro: motor de pÃ³lizas + `finance_audit_log` + evento de Finanzas (`financial_event_log`/`registrar_asiento` no existen en `backend/`, como documentÃ³ el lote 13). Sin pantalla: el caso de uso queda listo para TesorerÃ­a (no se pidiÃ³ UI). |
| SDLC-ASSET-009 | LISTO | (ver `git log`, `fix(activos)â€¦[SDLC-ASSET-009]`) | `tests/unit/assets/test_asset_file_policy.py` (30); activos unit + persistencia + composiciÃ³n + guardias + settings: 694 passed | MigraciÃ³n 483. `backend/domain/assets/services/asset_file_policy.py` (firma de contenido, HEIC por marca `ftyp`, OOXML con `vbaProject.bin` = macro), `backend/application/assets/document_upload.py`. La tabla de documentos de activos aÃºn no existe (persistencia de documentos no es de este Ã­tem): el caso de uso devuelve la entidad lista para guardar. |
