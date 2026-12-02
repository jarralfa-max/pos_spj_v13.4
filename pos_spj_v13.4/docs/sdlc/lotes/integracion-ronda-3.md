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
| SDLC-ARQ-SCOPE-001 | LISTO | `70fd0c3c` | `tests/integration/configuracion/test_branchless_session.py` (7); bootstrap + configuraciÃ³n + logÃ­stica + shell + guardias de alcance: 1268 passed, 1 failed (preexistente en `255511cc`: `test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them`) | Sin migraciÃ³n. `backend/domain/organization/branchless_session.py` (tabla de tipos y mÃ³dulos), `ApplicationContext.branchless`, `ApplicationContextBuilder.build(..., branchless=)`. Tipo de estaciÃ³n = el de ConfiguraciÃ³n â†’ Estaciones (`workstations.workstation_type`). **Supuestos a confirmar:** (1) Â«transversalÂ» = alcance de toda la empresa o de mÃ¡s de un sitio; (2) vocabulario local â†’ decisiÃ³n: `BACKOFFICE`â†’BACK_OFFICE, `ADMINISTRATION`â†’ADMIN, `DELIVERY_COORDINATION`â†’LOGISTICS (la tabla local no tiene LOGISTICS); (3) se abre sin sucursal si el usuario lo pide, si la estaciÃ³n no tiene ancla o si su alcance no cubre el sitio anclado. El parÃ¡metro `branchless=True` aÃºn no tiene control en la pantalla de inicio de sesiÃ³n (sin decisiÃ³n de UI). LogÃ­stica: `require_branch` falla cerrado; `create_shipment` exige destino explÃ­cito y en alcance (el origen de un embarque es proveedor/ubicaciÃ³n, no sucursal). Se agregÃ³ `can_access_branch` a 4 dobles de prueba de LogÃ­stica, como hizo el lote 24 con Compras/RRHH. |
| SDLC-SEC-003 | LISTO (estaciÃ³n) / BLOQUEADO (usuario) | `4fa9042f` | `tests/unit/central_sync/test_station_capabilities_quarantine.py` (26); central_sync + sync + central_sync integraciÃ³n: 128 passed | MigraciÃ³n PG `p007` (carril `pg`, no SQLite; sÃ³lo CI). `StationCapabilityAuthorizer` es el autorizador por omisiÃ³n (alias `StationScopedAuthorizer`); cuarentena = `CONFLICT/CAPABILITY_NOT_ALLOWED` + conflicto con detalle para el administrador (el `CHECK` de `sync_inbox.status` no admite otro estado, no se cambiÃ³ esquema). `CentralStationAdmin.register(workstation_type="POS")`. **BLOQUEADO:** Â«el central valida ademÃ¡s el permiso del usuarioÂ» necesita los usuarios y permisos replicados al central (Slice 7, no existe). **Supuesto a confirmar:** los hechos de consecuencia de una operaciÃ³n (la venta asienta en Finanzas, mueve Inventario y Fidelidad) entran en la capacidad que la produce (`CONTEXTS_BY_CAPABILITY`); sin eso toda caja POS mandarÃ­a a cuarentena sus asientos. Una estaciÃ³n sin tipo ni capacidades no envÃ­a nada (falla cerrado). |

No se tocó SDLC-WA-016 (va por `/sdlc-design`) ni `BACKLOG.md`.

### Migraciones de la fase B (motor oficial, bases temporales, `foreign_keys=ON`)

| Base | Resultado |
|---|---|
| Migrada con el árbol de `255511cc` + motor de HEAD | corren 440, 441, 442, 450, 460, 461, 480, 481, 482, 483; 368 versiones, 1715 objetos, sha `b52013260a59`; FK vacío, integridad ok |
| Nueva con el motor de HEAD | 368 versiones, mismo sha `b52013260a59`; FK vacío, integridad ok |
| Segunda corrida | 0 migraciones, mismo sha |
| `p007` (carril PostgreSQL) | registrada después de `p006`; no se corrió (sin `SPJ_TEST_PG_DSN`), queda para el job `central-postgres` |

`test_no_schema_changes_outside_migrations` (su función, fuera de pytest): OK. Detector F821 sobre los 58 `.py` tocados en la fase B: 0.

## Cierre — pruebas (2026-12-01, HEAD de la rama)

| Suite | Resultado | Fallos y origen |
|---|---|---|
| `compileall` | rc=0 | — |
| WhatsApp `whatsapp_service/tests` | 931 passed, 13 failed | Los 13 de la línea base (903/13 + 28 pruebas nuevas de WA-034/035); misma lista que antes de la fase B |
| Sync/central/offline | 160 passed | — |
| Seguridad (`tests/unit/security`, `tests/integration/security`) | 422 passed | — |
| WhatsApp lado ERP (WA-003/029/034/035/038, arranque, WA-009) | 36 passed | — |
| Pedidos | 522 passed | — |
| Activos + shell | 785 passed | — |
| Finanzas | 406 passed | — |
| Caja | 366 passed (+15 subtests) | — |
| Pagos | 125 passed | — |
| Ventas/POS | 749 passed, 1 failed, 1 xfailed | `test_sales_payment.py::…test_credit_approved_records_payment_and_registers_cxc`: falla igual en `255511cc` (árbol extraído con `git archive`); el lote 23 ya lo reportó (SDLC-CORE-002 cambió el `operation_id`) |
| Bootstrap + configuración + logística + shell + guardias de alcance (tras SCOPE-001) | 1268 passed, 1 failed | `test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them`: falla igual en `255511cc` (encuentra `app_version` en `sync_inbox_repository.py`) |
| `tests/architecture` archivo por archivo | 275 de 277 archivos `test_*.py` (sin `test_uuidv7_cutover_protection.py`, 11 h; `test_no_schema_changes_outside_migrations.py` verificado fuera de pytest, arriba): 963 passed, 18 xfailed (los de `known_failures.txt`), 1 xpassed, 0 failed tras los arreglos | Dos guardias rotas por la integración, ambas arregladas: (1) `test_frontend_infrastructure_imports_ratchet` — `0cfaf4fc` (SYNC-005, lote 20) sumó al shell el import de `station_transport` (3 > línea base 2); las pasadas de avisos de Pedidos y de replicación se componen en `backend/infrastructure/desktop/background_ticks.py` (mismas funciones, misma conexión; línea base intacta) → `89037f85`. (2) `test_no_legacy_imports::test_no_forbidden_root_namespace_imports` — `54f7cd63` (HYB-003, lote 20) importaba `migrations.engine` en `backend/infrastructure/central/health.py`; ahora `backend.infrastructure.db.migrations.engine` (mismo objeto vía shim CORE-008); en `255511cc` pasa (2 passed) → `c645548e`. El xpassed es `test_whatsapp_runtime_imports::test_import_is_independent_of_desktop…` (SDLC-WA-016 ya integrado): su entrada de `known_failures.txt` puede retirarse (decisión del responsable). |

## Preguntas abiertas (para el responsable)

1. **SDLC-WA-035:** la etiqueta «Dejar de recibir promociones» (28 caracteres) no cabe en un botón de respuesta de WhatsApp (máx. 20). ¿Qué texto corto usamos (p. ej. «No más promociones»)? Hasta entonces se reconoce el id y el texto, pero no se adjunta el botón.
2. **SDLC-SEC-003:** ¿confirmas que los hechos de consecuencia de una operación (asiento de Finanzas, movimiento de Inventario, puntos de Fidelidad de una venta) cuentan dentro de la capacidad que los produce (`CONTEXTS_BY_CAPABILITY`)? Sin esa lectura, toda caja POS mandaría a cuarentena sus asientos.
3. **SDLC-SEC-003 (BLOQUEADO):** la validación del permiso del USUARIO en el central espera el Slice 7 (usuarios y permisos replicados).
4. **SDLC-ARQ-SCOPE-001:** confirmar «transversal» = alcance de toda la empresa o de más de un sitio, y la equivalencia `DELIVERY_COORDINATION`→LOGISTICS (la tabla local de estaciones no tiene LOGISTICS). Falta decidir el control en la pantalla de inicio de sesión para pedir la sesión sin sucursal.
5. **SDLC-PAY-018:** sin pantalla de Tesorería para la liquidación (no se pidió); la tarifa por omisión es 0 % y 0 fijo (exige la comisión conocida) e IVA 16 %. ¿Se captura la tarifa real de Mercado Pago en Parámetros?
6. **SDLC-ASSET-009:** no existe aún tabla de documentos de activos; el caso de uso devuelve la entidad verificada para cuando exista su repositorio.

## Fase C — respuestas del 2026-12-01

Base: `37102669`. Cada respuesta se aplicó como ajuste del ítem ya hecho (prueba que reproduce lo que falta → cambio → pruebas del ítem y del módulo → commit).

| Ítem | Estado | Commit | Qué cambió | Prueba | Migración |
|---|---|---|---|---|---|
| SDLC-WA-035 | LISTO | `a13e6dda` | Etiqueta corta «No más promociones» (18 caracteres; id `promo_baja`). `send_message` adjunta el botón a TODO mensaje `MARKETING`: un texto simple se vuelve mensaje con botón, una lista gana una fila propia («Promociones»), y si ya hay 3 botones o 10 filas sin la baja el mensaje NO se envía (no se quita el botón de nadie; `OptOutButtonDoesNotFit`). Siguen reconociéndose el id, la etiqueta corta (= frase «NO MAS PROMOCIONES»), el texto largo tecleado «Dejar de recibir promociones» (`OPT_OUT_TYPED_PHRASE`) y las frases exactas. Transaccionales sin cambio. | `whatsapp_service/tests/test_wa035_marketing_opt_out.py` (+6, 29 en total; las 5 nuevas de envío fallaban antes del cambio) | — |
| SDLC-SEC-003 | LISTO (estación) — el permiso del USUARIO sigue fuera (SDLC-SEC-007) | `b7b23b8f` | Cada capacidad separa áreas PROPIAS (`OWN_CONTEXTS_BY_CAPABILITY`) de áreas que toca como CONSECUENCIA (`CONSEQUENCE_CONTEXTS_BY_CAPABILITY`). Un hecho de consecuencia pasa sólo si trae el identificador de la operación de origen y ese origen es un área propia de la MISMA capacidad (`allows_fact`/`origin_of`); si no, cuarentena como antes (`CONFLICT/CAPABILITY_NOT_ALLOWED`, se guarda, conflicto con `reason` = `CONSEQUENCE_WITHOUT_ALLOWED_ORIGIN` o `CONTEXT_NOT_ALLOWED` y el `origin` hallado). POS: asiento de la venta, su movimiento de inventario y sus puntos pasan; asiento suelto, ajuste manual y puntos sin venta, a cuarentena. | `tests/unit/central_sync/test_station_capabilities_quarantine.py` (+16, 42 en total), `tests/integration/inventory/test_inventory_reservations.py` (+2) | — |
| SDLC-ARQ-SCOPE-001 | LISTO | `a965e5c9` | Selector «Sucursal» en el inicio de sesión. Regla pura `session_branch_choice` (domain), consulta `SessionBranchChoiceQuery` (application) compuesta en `ApplicationContextBuilder.session_branch_choice`; la ventana sólo presenta y entrega `session_branch_selection`; el coordinador la pasa a `build(branchless=…, session_branch_id=…)`, que la valida (perfil transversal + estación LOGISTICS/BACK_OFFICE/ADMIN + sucursal en su alcance) y la registra en `audit_logs` (`USER_SESSION_BRANCH_SELECTED`: sesión, elegida, ancla, estación y tipo). Aparece sólo a usuario transversal (toda la empresa o >1 sitio) en LOGISTICS (incl. `DELIVERY_COORDINATION`), BACK_OFFICE o ADMIN; opciones = sus sucursales activas + «Todas (sin sucursal)»; valor inicial = la sucursal anclada; sin ancla o fuera de su alcance, nada preseleccionado (se elige; «Todas» nunca por omisión). **Ajuste a la fase B:** el armado del contexto ya no abre la sesión sin sucursal por su cuenta (sin ancla o sin alcance del ancla); sólo si se eligió. Componentes del sistema de diseño: `StandardComboBox` en el `QFormLayout` existente. | `tests/integration/configuracion/test_branchless_session.py` (+7, 14 en total), `tests/ui/test_login_window.py` (+3), `tests/ui/test_authentication_coordinator.py` (+1); fixture de QApplication de módulo | — |
| SDLC-PAY-018 | LISTO | `6c19df4b`, `dcedeefa` | (a) Parámetros: `payments.processor_fee_tariffs` (JSON: medio `POINT`/`PAYMENT_LINK`/`QR` → días de liberación, 0 = al momento → `percent`, `fixed`, `vat_percent`; omisión `{}`, ámbitos GLOBAL y BRANCH; validación pura en `backend/domain/finance/services/processor_fee_tariff.py`, sin aproximar con otro medio/plazo). Las claves de la fase B quedan como tarifa general de compatibilidad (sólo si el medio/plazo no tiene tarifa propia). (b) La comisión REAL del reporte es obligatoria. Con tarifa: asiento 1 (liquidación) = Debe 1110 depósito real, Debe 6140 comisión estimada, Debe 1170 IVA estimado, Haber 1115 lo explicado; asiento 2 (diferencia, `RECONCILIATION_ADJUSTMENT`, operación derivada) = 6140 y 1170 por real − estimada contra la 1115 (cargo si la real fue mayor, abono si menor). El banco queda con un renglón igual al depósito (concilia 1:1), la 1115 se salda por el bruto y la comisión termina en la real. Cuentas: las del perfil `PROCESSOR_SETTLEMENT` y el espejo de la cuenta de procesadores (no hacía falta cuenta nueva: no quedó BLOQUEADO). Sin tarifa: un solo asiento con la real. Rastro: movimiento de tesorería, `finance_audit_log` y evento con estimada, real, diferencia e id del asiento de diferencia. Sin pantalla (SDLC-PAY-030). | `tests/integration/finance/test_processor_settlement.py` (13: 7 nuevas/ajustadas) | **484** (`payments.processor_fee_tariffs` en el catálogo gobernado) |

### SDLC-SEC-003 — cómo llevan hoy los hechos derivados su operación de origen (evidencia)

- `correlation_id`/`causation_id` del sobre: ningún contexto de éstos los llena (sólo Compras, Activos, Mermas, Logística y la reserva de producción): no se usan.
- Finanzas: el motor de pólizas publica `source_module` + `source_document_id` de la `PostingReference` (`posting_engine.py::_publish`). Venta = `("sales", sale_id)`, devolución `("sales", return_id)`, corte `("cash", shift_id)` (alias → `cash_register`), producción `("production", …)` (alias → `meat_processing`), Tesorería `("treasury", …)` (alias → `finance`), manual/propio = `"finance"` (no cuenta como origen).
- Inventario: el movimiento publica `document_module` + `source_document_type` + `source_document_id` (`movement_posting.py`). Ajuste manual = `document_module="inventory"` (no cuenta como origen).
- Fidelidad: `payload.ledger.sale_id` (`loyalty/use_cases/_base.py::_ledger_fields`); sin venta, `null`. Sorteos: `source_sale_id`.
- **Sin referencia, corregido en el productor**: las reservas de inventario (`INVENTORY_RESERVED/ALLOCATED/RESERVATION_RELEASED/FULFILLED/EXPIRED`, las usa el cobro POS) no decían de qué documento eran; ahora publican `source_document_type` (= `ReservationSource`, p. ej. `SALE`) y `source_document_id` de la reserva (dato que ya tenía la entidad). Cambio aditivo en el payload.
- **Sin referencia, decidido con evidencia → cuarentena** (no se inventa un origen; queda para el administrador): `FISCAL_PERIOD_OPENED` (lo abre el motor al asentar la primera venta del mes; su payload no nombra la venta), los eventos de obligación comercial que asienta la venta de vales prepagados (`obligation_id`/`source_instrument_id`, sin venta) y los asientos de cupones/recompensas con `source_module` `commercial_instruments`/`loyalty` (su origen no es un área propia de POS), y las reservas `RECONSTRUCTION` (sin tipo mapeado). Cerrarlo exige que esos productores publiquen la venta de origen (candidato a ítem nuevo; no se hizo aquí).
- **Riesgo residual** (documentado también en `station_capabilities.py`): (1) SDLC-SEC-007 / Slice 7: el central no valida el permiso del USUARIO; dentro de lo que su estación permite, un usuario sin permiso puede enviar eventos. (2) El central verifica que el hecho TRAE el identificador de origen, no que ese origen exista en el libro central (una estación comprometida podría citar una venta inventada); verificarlo exige ordenar la ingesta por dependencia de hechos.

### Migraciones de la fase C (motor oficial, bases temporales, `foreign_keys=ON`)

| Base | Resultado |
|---|---|
| Migrada con el árbol de `37102669` (git archive) | 368 versiones, 1715 objetos, sha `b52013260a59` (= fase B); FK vacío, integridad ok |
| La anterior + motor de HEAD | corre sólo `484`; 369 versiones, 1715 objetos, sha `b52013260a59` (sin DDL); FK vacío, integridad ok; `payments.processor_fee_tariffs` = `JSON_SCHEMA` |
| Nueva con el motor de HEAD | 369 versiones, mismo sha; FK vacío, integridad ok |
| Segunda corrida sobre la nueva | 0 migraciones, mismo sha |

`test_no_schema_changes_outside_migrations` (su función, fuera de pytest): OK. Detector F821 sobre los 25 `.py` tocados en la fase C: 0.

### Pruebas de cierre de la fase C (HEAD de la rama)

| Suite | Resultado | Fallos y origen |
|---|---|---|
| `compileall` | rc=0 | — |
| WhatsApp `whatsapp_service/tests` | 937 passed, 13 failed | Los 13 de la línea base (931/13 + 6 nuevas). En una primera corrida aparecieron además 2 de `test_application_factory.py` (salud) que en la repetición pasaron: intermitentes, no tocan lo cambiado |
| WhatsApp lado ERP (WA-003/029/034/035/038, arranque) | 28 passed | — |
| Sync/central/offline + Inventario (unit+integración, incl. `central_pg` saltadas sin PG) | 1013 passed, 6 skipped | — |
| Ventas/POS (unit + `integration/sales` + cobro de punta a punta) | 772 passed, 1 failed, 3 xfailed | `test_sales_payment.py::…test_credit_approved_records_payment_and_registers_cxc`: el mismo preexistente de la fase B |
| Finanzas + Pagos + Parámetros (unit+integración) | 701 passed | — |
| Bootstrap + configuración (integración) | todas pasaron (primera corrida con `-x`: 482 passed antes de detenerse en el primer fallo de logística) | — |
| Logística (integración, completa) | 73 passed, 3 failed | `test_container_labels_qr_20261017.py::test_preview_decodes_with_the_same_reader_the_phone_uses` y `::test_pwa_loads_without_javascript_errors_in_an_old_browser` («jsQR no cargó»): fallan igual en `255511cc` (árbol extraído), dependen del entorno; `test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them`: el preexistente de la fase B |
| Unit bootstrap/configuración/logística/shell/seguridad + inicio de sesión (UI) | 955 passed | — |
| Integración shell + seguridad | 328 passed | pytest terminó y el proceso quedó colgado al salir hasta el `timeout` (rc 124); el resumen se imprimió completo |
| `tests/architecture` relacionados (imports, UI sin SQL, dinero/Decimal, UUIDv7, permisos, migraciones, finanzas, sync, WhatsApp, `test_known_failures_only_shrink`) | 106 archivos en una corrida: 311 passed, 3 xfailed, 1 xpassed | El xpassed es el que ya señaló la fase B (`test_whatsapp_runtime_imports`, SDLC-WA-016 integrado); `test_known_failures_only_shrink` pasa. Sin `test_uuidv7_cutover_protection.py`; `test_no_schema_changes_outside_migrations` fuera de pytest (arriba) |

### Preguntas nuevas de la fase C

1. **SDLC-WA-035:** el botón se adjunta a los mensajes interactivos (texto/botones/lista). Un mensaje de marketing por PLANTILLA (`send_template`, fuera de la ventana de 24 h) no puede llevar un botón agregado al enviar: los botones de respuesta rápida se definen al aprobar la plantilla en Meta. Además el webhook no reconoce hoy el tipo `button` (respuesta rápida de plantilla): `MessageType("button")` no existe y el mensaje se descarta. ¿Se crean las plantillas de marketing con el botón «No más promociones» (payload `promo_baja`) y se agrega ese tipo al webhook como ítem nuevo?
2. **SDLC-SEC-003:** los hechos derivados de una venta que hoy no nombran la venta (`FISCAL_PERIOD_OPENED`, obligaciones de vales prepagados, asientos de cupones/recompensas con origen `commercial_instruments`/`loyalty`, reservas `RECONSTRUCTION`) van a cuarentena desde una caja POS. ¿Se abre un ítem para que esos productores publiquen la venta de origen, o se acepta la cuarentena hasta entonces?
3. **SDLC-PAY-018:** el formato de la tabla de tarifas es un JSON en Parámetros (sin pantalla dedicada; la de Tesorería es SDLC-PAY-030). Confirmar los nombres de medio `POINT`, `PAYMENT_LINK`, `QR` y que el plazo se capture en días (0 = al momento).

## Incidente de entorno

Por un error de ruta se creó la carpeta vacía `C:\DIEGOR~1` (con subcarpetas vacías `AppData\Local\Temp\…`). Los archivos se borraron; la carpeta no se pudo quitar (la protección de borrado lo impide). Está vacía y se puede eliminar a mano.

