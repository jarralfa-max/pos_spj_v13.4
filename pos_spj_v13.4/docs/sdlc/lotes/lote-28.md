# Lote 28 — Mercado Pago

- **Rama:** `fix/lote-28`, desde `sdlc/sdlc-sync-006` @ `e70ae22a`
- **Fecha:** 2026-12-07
- **Migraciones:** 486 (`processor_settlement_reconciliation`, SDLC-PAY-019). Quedan libres 487, 488 y 489.
- **Dinero:** ningún cambio del lote mueve dinero ni asienta. La importación del reporte de liquidación es información; el depósito lo asienta (balanceado) `SettleProcessorPayoutUseCase` de SDLC-PAY-018, sin cambios.
- **Red:** ninguna prueba llama a Mercado Pago ni usa credenciales reales. El SDK oficial corre contra un cliente HTTP falso.

## Estado por ítem

| Ítem | Estado | Commits |
|---|---|---|
| SDLC-PAY-019 | **LISTO** | `8b13a946`, `9228697f` (corrección hallada al revisar el diff) |
| SDLC-PAY-022 | **LISTO** (con alcance pendiente anotado) | `d582c076` |
| SDLC-PAY-009 | **LISTO** | `f2e88dd9` |
| SDLC-PAY-011 | **LISTO** | `c6a55afc` |

## SDLC-PAY-019 — conciliación de liquidaciones

**Causa:** el cobro con el procesador no tenía ciclo propio después de la venta. No había forma de saber qué cobros ya liquidó Mercado Pago, cuáles faltan o cuáles no cuadran, ni de unirlos con el depósito de Tesorería.

- **Dominio** (`backend/domain/payments/settlement.py`): ciclo `CAPTURED → AWAITING_SETTLEMENT → SETTLED → RECONCILED`. Las excepciones son `MISSING_PROVIDER_TRANSACTION`, `SETTLEMENT_MISMATCH`, `DUPLICATE_REFERENCE`, `UNKNOWN_FEE`, `PARTIAL_REFUND` y `MANUAL_REVIEW_REQUIRED`. El emparejamiento es puro (`match_settlement_report`). Los contracargos y los reembolsos de cobros ya conciliados van a revisión manual; nunca se fuerzan.
- **Lector del CSV** (`backend/infrastructure/payments/mercado_pago_settlement_report_reader.py`): reconoce las columnas del reporte de liquidación con alias, guarda la huella SHA-256, cuenta los tipos desconocidos y detiene la importación si un renglón es ilegible.
- **Casos de uso** (`backend/application/payments/settlement.py`):
  - importar: idempotente por `operation_id`; el mismo archivo no entra dos veces.
  - conciliar contra el depósito de Tesorería: sólo cobros `SETTLED`, misma moneda y suma de netos exactamente igual al depósito. Un depósito se concilia una sola vez (`9228697f`).
  - resolver una excepción, con nota y autor.
  - reporte por sucursal, caja, estación, cajero, terminal, proveedor, método, estado y fechas, con alcance por sucursal.
- **Migración 486:** tablas `processor_settlement_imports`, `processor_settlement_lines` y `processor_captures`. Montos en TEXT `Decimal` e ids UUIDv7. Está registrada en `backend/infrastructure/db/migrations/engine.py` y documentada en `migrations/MIGRATION_LOG.md`. Se probó con el motor oficial sobre una base nueva en el directorio temporal: crea las tablas, es idempotente, `integrity_check` da ok y `foreign_key_check` sale vacío.
- **Prueba:** `tests/integration/payments/test_processor_settlement_reconciliation.py`, con 9 pruebas. Incluyen el ciclo completo contra un depósito de PAY-018, el neto distinto del depósito, las excepciones, el archivo repetido, el renglón ilegible, la revisión manual, el reporte con alcance, el reembolso tardío y el depósito conciliado dos veces.
- **No cubre:** no hay pantalla. Los casos de uso no exigen permiso porque todavía no tienen llamador de UI; al cablearlos hará falta un permiso de Tesorería. Los contracargos se resuelven en SDLC-PAY-021.

## SDLC-PAY-022 — fuente única del token, ambiente y ciclo de vida

**Causa:** el token se leía por varias vías: el resolvedor con respaldos y escrituras, y `SavePaymentProviderSettingsUseCase` como vía legada. No había ambiente, rotación ni revocación, y una credencial guardada se mostraba «Configurado» sin haberse probado nunca.

- **Instancia de integración:** ahora tiene ambiente `PRODUCTION`/`SANDBOX` (omisión: `PRODUCTION`). Editar no lo cambia; para eso existe «Cambiar ambiente».
- **Casos de uso nuevos:** `ChangeIntegrationEnvironmentUseCase`, `RotateIntegrationCredentialUseCase` y `RevokeIntegrationCredentialUseCase`. Los tres exigen `CONFIGURACION.integracion.secretos` en el backend, dejan rastro en `audit_logs` (sin el valor) y registran un chequeo fallido, así que hay que volver a probar. Revocar exige motivo. Los botones están en Configuración → Integraciones.
- **Estado de la credencial:** «Conectado» sólo aparece si la última prueba *automática* fue exitosa y es posterior a la última rotación. Una credencial guardada sin probar muestra «Configurado (sin verificar)».
- **Prueba de conexión:** usa el SDK (`/users/me`). Rechaza un token `TEST-` en producción y una cuenta distinta de la esperada. Nunca muestra el token.
- **Resolvedor** (`mercadopago_credential_resolver.py`): estricto. Exige exactamente una instancia activa por ambiente, no tiene respaldos y no escribe.
- **Vía legada eliminada:** `SavePaymentProviderSettingsUseCase` y su comando. También se eliminó `tests/integration/integrations/test_mercadopago_credential_resolver.py`, que importaba `services.mercado_pago_service`, un módulo que ya no existe. Su cobertura pasó a la prueba nueva.
- **Prueba:** `tests/integration/configuracion/test_mercadopago_credential_lifecycle.py`, con 5 pruebas; 4 fallaban sobre el código base.
- **Pruebas adaptadas** por cambio intencional de comportamiento:
  - `test_integration_connection_test.py`: el verificador ahora recibe la configuración.
  - `test_whatsapp_credentials_regression.py` y `tests/unit/test_integraciones_page.py`: ahora esperan «Configurado (sin verificar)».
  - `tests/unit/configuracion/test_configuracion_use_cases_backend_authorization.py`: la tabla incluye los 3 casos de uso nuevos con su permiso.
- **Pendiente (preguntas para el responsable):**
  1. El microservicio todavía acepta `MP_ACCESS_TOKEN` del entorno como respaldo (`whatsapp_service/config/settings.py:135-143`). ¿Su paso a la fuente única es parte de SDLC-PAY-014/PAY-025 o de este ítem?
  2. La parte del instalador choca con la decisión de PAY-001 de tener el token en cada caja, temporalmente. No se tocó.
  3. El alcance de Point del token no se verifica; lo hace SDLC-PAY-012.

## SDLC-PAY-009 — adaptador de Orders API (Point)

**Causa:** no existía un adaptador real de `PaymentProviderPort` para Mercado Pago; sólo el proveedor falso. Además, la capa anticorrupción no aprobaba `processed/processed`, que la documentación vigente marca como cobro acreditado.

- **`MercadoPagoOrdersProvider`** (`backend/infrastructure/payments/mercado_pago_orders_provider.py`) usa el SDK oficial con un cliente HTTP inyectable. Se validó contra la documentación de Orders API el 2026-12-07.
- **Crear orden:** `POST /v1/orders` tipo `point`, con `external_reference` igual al id de la intención y el monto como texto con 2 decimales. Lleva `X-Idempotency-Key` igual a la clave de la intención: un reintento devuelve la misma orden. El SDK no reintenta por su cuenta.
- **Consultar y cancelar:** cancela con `x-allow-cancelable-status: at_terminal`. Un 202 o un 409 se resuelven consultando la orden.
- **Errores:** red, timeout, respuesta ilegible o 5xx dejan la intención DESCONOCIDA. Un 4xx es definitivo.
- **Token:** sólo sale de la fuente única (`from_integration`). Nunca aparece en `repr` ni en mensajes.
- **Capa anticorrupción** (`mercado_pago_status_acl.py`): `processed` con detalle `accredited`/`processed` aprueba; `partially_refunded` va a revisión.
- **Prueba:** `tests/integration/payments/test_mercado_pago_orders_provider.py`, con 11 pruebas; 2 fallaban con la capa anticorrupción anterior.
- **No cubre:**
  - QR y Checkout: la referencia de QR dio 404 y no se pudo verificar.
  - Reembolso: queda para SDLC-PAY-020.
  - Vinculación de terminal: queda para SDLC-PAY-012.
  - Búsqueda por `external_reference` sin id de orden: no está en la referencia verificada; devuelve `None`.
  - Versión del SDK: `requirements-release` fija `mercadopago==3.6.0` y el venv de desarrollo tiene 2.3.0. La API usada (`order()`, `RequestOptions`, `HttpClient`) es la misma en ambas.

## SDLC-PAY-011 — recuperación por consulta

**Causa:** una intención que quedaba CREATED, PENDING o UNKNOWN (respuesta perdida, POS reiniciado o webhook que nunca llega) no tenía quién la resolviera.

- **`RecoverPendingPaymentIntentsUseCase`** (`backend/application/payments/recovery.py`) consulta al proveedor mediante `RefreshPaymentIntentUseCase`. Nunca llama a `create_order`.
  - Respeta un margen de gracia de 60 s, salvo cuando se pide para una intención concreta.
  - Un proveedor caído no cambia nada.
  - Un resultado tardío se aplica una vez y avisa en la campana del cajero (`notification_inbox`, clave de deduplicación).
- **Tarea periódica:** `payments.recovery` corre cada 2 minutos en el shell (`desktop_shell_window_composition.py`). Sin cobros abiertos no construye el proveedor; sin credencial no hace nada.
- **Repositorio:** `PaymentIntentRepository.list_open(provider, updated_before, limit)`.
- **Prueba:** `tests/integration/payments/test_payment_recovery_by_query.py`, con 6 pruebas: respuesta perdida, POS reiniciado con base en archivo, webhook que no llega, gracia y consulta bajo demanda, proveedor caído, aviso único y ciclo sin cobros abiertos.
- **No cubre:**
  - El botón «recuperar estado» del POS: el caso de uso ya acepta `intent_id`, pero el cableado de la pantalla es SDLC-PAY-013.
  - Las intenciones de Mercado Pago sin `provider_order_id` siguen DESCONOCIDAS: la consulta por referencia no está verificada y las resuelve el reintento con la misma clave o una persona.

## Pruebas finales

Todas las corridas se hicieron desde `pos_spj_v13.4/` con `QT_QPA_PLATFORM=offscreen` y `-p no:cacheprovider`.

- **`python -m compileall -q .`:** sin errores.
- **Pagos y áreas tocadas: 155 passed en 80 s.** La corrida incluyó:
  - `tests/integration/payments` y `tests/unit/domain/payments`;
  - `tests/integration/finance/test_processor_settlement.py`;
  - `tests/integration/sales/test_mixed_payment_with_electronic_portion.py` y `test_sale_waits_for_electronic_payment.py`;
  - `tests/integration/shell/test_desktop_shell_window_composition.py`;
  - `tests/integration/bootstrap/test_outbox_drain_coverage.py` y `test_main_startup_gates.py`;
  - `tests/unit/security/test_redaction_filter_installed.py`.
- **Después de la corrección `9228697f`:** `test_processor_settlement_reconciliation.py` y `test_processor_settlement.py` dieron 22 passed.
- **Configuración e integraciones (PAY-022): 336 de 336.** La primera corrida dio 334 passed y 2 failed; las 2 eran expectativas viejas, se adaptaron y la nueva corrida dio 125 passed. La corrida incluyó:
  - en `tests/integration/configuracion`: `test_configuracion_integration_management_use_cases`, `test_configuracion_backend_authorization`, `test_integration_connection_test`, `test_whatsapp_credentials_regression` y `test_mercadopago_credential_lifecycle`;
  - `tests/unit/configuracion`, `tests/unit/test_integraciones_page.py` y `tests/unit/test_configuracion_ui_workspace.py`;
  - `tests/architecture/test_configuracion_ui_guardrails.py`;
  - `tests/integration/test_configuracion_external_integrations.py` y `test_wa038_orders_notices_use_integration_credential.py`;
  - `tests/integration/integrations`.
- **`tests/architecture` completo:** se detuvo a los 10 minutos con 39 pruebas pasadas, sin fallas. La línea base del 2026-10-28 midió 1302 s para la suite completa. Se colgó en `test_assets_guardrails_are_not_vacuous.py::test_no_migration_or_schema_creates_legacy_asset_tables`, mientras otra corrida competía por la máquina.
- **Arquitectura de las áreas tocadas:** 23 archivos, 118 pruebas: configuración (6 archivos), dinero sin float, SQL fuera de la UI (3), migraciones registradas, UUID, finanzas, importaciones frontend/infraestructura, legacy, `known_failures`, shell, PostgreSQL y nacimiento limpio. Pasaron 86 sin falla antes del tope de 10 minutos. Se reintentó `test_clean_birth_guardrails.py` solo: pasaron 6, y `test_raffle_subsystem_born_clean_and_ddl_lives_in_migration` no terminó en 10 minutos y se detuvo. Esa prueba corre la cadena completa de migraciones. Por eso se corrió aparte la misma cadena (`m000` + `engine.up` en memoria): terminó en 63 s, crea las 3 tablas de la 486 y `foreign_key_check` sale vacío. La lentitud está en el resto de la prueba, no en la migración nueva.

## Fallas preexistentes

- Ninguna falla observada es atribuible al lote. Las únicas fallas fueron las 2 expectativas de PAY-022, que se adaptaron.
- Sin verificar por tiempo: las 32 pruebas de `test_clean_birth_guardrails.py` que no alcanzaron a correr y el resto de `tests/architecture`. La línea base registra 22 fallas preexistentes en `tests/architecture`, sin nombres, así que no se pudieron comparar una por una.
