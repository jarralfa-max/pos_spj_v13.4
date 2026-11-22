# Lote 13 — Clientes y fidelidad (ronda 2)

- **Rama:** `fix/lote-13`, sale de `claude/erp-financial-bounded-context-uqxz6b` (`a6ae261a`).
- **Migraciones:** ninguna (el rango 404–406 no se usó).

## Resumen por ítem

| Ítem | Estado | Commit |
|---|---|---|
| SDLC-CRM-001 | LISTO | `16338ed4`, `2885a3b9` (orden FIFO) |
| SDLC-CRM-002 | LISTO, con alcance acotado a lo que nombra la evidencia | `60c86fb5`, y la lista de lo conservado en el commit de este informe |
| SDLC-CRM-003 | ESPERA: depende de SDLC-WA-003, que está bloqueado | — |
| SDLC-LOY-001 | LISTO, sin asiento de breakage (ver decisiones) | `f966c39d`, `eb13fa6a` (regla de fecha del POS) |

## Detalle

### SDLC-CRM-001 — fusión de clientes

- **Problema confirmado** en `merge_use_cases.py:112-139` (antes del cambio):
  - `UPDATE customer_credit_profiles` directo.
  - El perfil AUTHORIZED del fusionado se cerraba sin mirar su saldo.
  - Fidelidad no se tocaba: los puntos quedaban en una cuenta que ya nadie encontraba.
- **Cambio:**
  - `backend/application/customer_credit/use_cases/customer_merge_use_case.py` (`ConsolidateCreditOnCustomerMergeUseCase`):
    - Si el superviviente no tiene perfil, hereda el del fusionado.
    - Si ambos tienen perfil y el fusionado no debe nada, el suyo se cierra.
    - Si el fusionado debe, su perfil NO se cierra. Su deuda ya cuenta para el superviviente por `CustomerIdentityResolver`.
    - La operación queda registrada en `customer_credit_audit_log`.
  - `backend/application/loyalty/use_cases/customer_merge_use_cases.py` (`TransferLoyaltyOnCustomerMergeUseCase`):
    - Si el superviviente no tiene cuenta, hereda la del fusionado.
    - Si ambos tienen cuenta, el saldo pasa con un par `TRANSFER_OUT`/`TRANSFER_IN` por acumulación viva (FIFO), conservando su vencimiento y el valor del punto. Después la cuenta del fusionado se cierra.
    - La fusión se rechaza si hay puntos apartados o pendientes, o si la cuenta destino está cerrada o la de origen suspendida.
    - El puente `finance_posting.py` ya contabiliza los traspasos; no se escribe ningún asiento a mano.
  - `ExecuteCustomerMergeUseCase` invoca los dos casos de uso como puertos inyectables dentro de su transacción. Si alguno se niega, revierte todo.
  - Repositorios: `reassign_customer` en el de perfiles de crédito y en el de cuentas de fidelidad.
- **Pruebas:**
  - `tests/integration/crm43/test_sdlc_crm_001_merge_credit_loyalty.py`. Antes del arreglo fallaban 7 de 8; hoy pasan las 8.
  - `tests/integration/loyalty/test_sdlc_crm_001_loyalty_merge_finance.py`:
    - Orden FIFO de lo traspasado. Esta prueba encontró que las acumulaciones llegaban invertidas y que la caducidad de la vieja se llevaba puntos ganados después; corregido en `2885a3b9`.
    - El puente Fidelidad→Finanzas sobre una fusión: sin fallidos, el pasivo 2130 queda intacto y las pólizas cuadran.
- **Pendiente:** no tiene `spec.md` ni revisión independiente, y es T0. Esa revisión sigue debiéndose.

### SDLC-CRM-002 — anonimización

- **Problema confirmado** en `anonymize_customer_use_case.py:46-47`: la anonimización solo limpiaba el maestro de clientes.
- **Cambio:** `AnonymizeCustomerUseCase` llama, dentro de su transacción y con todas las identidades del cliente (canónica, histórica y fusionadas), a un borrador por cada almacén que nombra la evidencia. Ningún borrador elimina filas.

  | Borrador | Tabla con datos en claro | Columnas que limpia |
  |---|---|---|
  | `customers/legacy_personal_data_eraser.py` | `clientes` | `nombre`, `apellido`, `apellido_paterno`, `telefono`, `email`, `direccion`, `notas` (se conserva el RFC) |
  | `whatsapp_channel/personal_data_eraser.py` | `whatsapp_identities` | número; la identidad queda `BLOCKED` |
  | | `whatsapp_conversations` | `context_json` |
  | | `whatsapp_delivery_requests` | domicilio y teléfono |
  | | `whatsapp_outbox` | teléfono y contenido; lo pendiente pasa a `DEAD_LETTER` |
  | | `pedidos_whatsapp` | nombre, teléfono y domicilio |
  | `sales/personal_data_eraser.py` | `ventas` | `direccion_entrega` (la venta canónica `sales` no guarda datos personales) |

  - `customer_privacy/personal_data_scrub.py` es la utilería común. Tolera que falten tablas o columnas en instalaciones viejas.
  - `personal_data_erasure.RETAINED` documenta lo que se conserva y por qué. Esa lista viaja en el resultado y en `customer_privacy_audit_log`.
- **Prueba:** `tests/integration/crm43/test_sdlc_crm_002_anonymize_everywhere.py`. Falla sin el cambio en el caso de uso (verificado).

### SDLC-LOY-001 — cupones que no caducan

- **Problema confirmado:** `ExpireCouponsUseCase` (`coupon_use_cases.py:265`) no tenía ningún llamador fuera de las pruebas.
- **Cambio:** `loyalty_sales_tick` (`backend/bootstrap/wiring/event_wiring.py`), que se ejecuta al arranque y en el ciclo periódico del shell, caduca los cupones vencidos antes de pasar el puente Fidelidad→Finanzas. Si falla, no propaga el error y lo reintenta en la siguiente pasada.
- **Regla de fecha** (`eb13fa6a`): el barrido compara `valid_to` con su misma precisión, como ya lo hace el POS (`customer_benefits_query.py:290`). Un cupón «válido hasta» una fecha sirve todo ese día (UTC); los lotes impresos guardan solo la fecha.
- **Prueba:** `tests/integration/loyalty/test_sdlc_loy_001_coupon_expiry.py`. Falló antes del arreglo con `ACTIVE != EXPIRED`.

## Pruebas

- Suites de módulo: `tests/integration/{crm43,customers,customer_privacy,customer_credit,loyalty}` y `tests/unit/{customers,customer_privacy,customer_credit,loyalty}`. Dieron 942 passed con CRM-001 y CRM-002 aplicados.
- `tests/unit/commercial_instruments` + `test_loyalty_live_wiring.py` + la prueba de LOY-001: 69 passed.
- `tests/architecture` y `compileall`: ver la sección siguiente.

## Resultados finales

Todas las corridas son sobre `e75abf6d`, el último commit de código.

- **`python -m compileall -q .`:** sin errores.
- **`tests/architecture` completo:** 935 passed, 1 skipped, 23 xfailed, 1 xpassed, 0 failed (48 min 50 s).
  - El XPASS es `test_whatsapp_runtime_imports.py::test_import_is_independent_of_desktop_and_does_not_change_python_path`. Figura en `known_failures.txt` (SDLC-WA-016) y no lo arregló este lote, así que su línea se conserva.
  - No se agregó nada a `known_failures.txt`.
  - `test_known_failures_only_shrink.py` y `test_standalone_migrations_registered.py` pasan.
- **Suites de módulo:** 942 passed sobre CRM-001 y CRM-002, y 186 + 211 passed después de los commits de seguimiento:
  - `tests/integration/crm43`, `tests/integration/customers`, `tests/integration/customer_privacy`, `tests/integration/customer_credit`, `tests/integration/loyalty`;
  - `tests/unit/customers`, `tests/unit/customer_privacy`, `tests/unit/customer_credit`, `tests/unit/loyalty`, `tests/unit/commercial_instruments`.
- **Fallos preexistentes:** ninguno nuevo. Las suites de las áreas tocadas no tienen fallos.
- **Incidente de entorno:** una primera corrida de `tests/architecture` (sin salida por línea) quedó colgada más de 11 h.
  - Sus dos procesos `python -m pytest tests/architecture` (PID 14308 y 15032) no se pudieron terminar: el clasificador de permisos negó matarlos. Hay que cerrarlos a mano.
  - La segunda corrida, con `-v`, terminó normal.

## Decisiones a confirmar

Las preguntas de la primera entrega (CxC con saldo, almacenes fuera de alcance, breakage de cupones y zona horaria) ya tienen respuesta y están aplicadas: ver la sección siguiente. Siguen abiertas:

1. **CRM-001: límite de crédito.** Cuando ambos clientes tenían perfil, se conserva el del superviviente con su límite; el del fusionado se cierra. ¿Se suma o se revisa el límite?
2. **CRM-001: lo que no se traspasa.** Membresías, nivel y vales/tarjetas de fidelidad ligados al fusionado no se traspasan, salvo cuando el superviviente hereda la cuenta completa.
3. **CRM-001: fusión con puntos apartados.** La fusión se rechaza mientras el fusionado tenga puntos apartados o pendientes. Los puntos traspasados quedan como las acumulaciones más nuevas del superviviente: se consumen después de las suyas.
4. **CRM-002: qué conserva Ventas por obligación fiscal.** La regla aplicada a «los requeridos según sea el caso»:
   - Se conservan: RFC, razón social, domicilio fiscal o de facturación, `sale_invoice_requests`, folios, importes, fechas e id del cliente.
   - Se borran: nombre, teléfono y domicilio de entrega.
5. **CRM-002: WhatsApp.** La identidad del cliente anonimizado queda `BLOCKED` (si vuelve a escribir, nace otra) y lo pendiente en `whatsapp_outbox` pasa a `DEAD_LETTER`. Las colas legacy no se tocan («solo direcciones»).
6. **CRM-002: `delivery_orders`.** El trinquete de SDLC-ORD-003 lo congela; ver la sección siguiente.
7. **LOY-001: zona horaria.**
   - Por defecto es `America/Mexico_City`, que se usa cuando no hay zona configurada en la sucursal ni en la empresa.
   - El barrido usa la zona de la empresa, no la de cada sucursal.
8. **LOY-001: pasivo de cupones.**
   - Las cuentas salen del perfil PROMOTIONAL_COUPON que ya siembra Finanzas: 2134 «Saldos promocionales no reembolsables» como pasivo, 4203 «Contra-ingreso por cupones» como cargo de la emisión y 7110 como breakage. No es la 2130 (esa es la de puntos). ¿Se confirma?
   - Si un cupón de valor fijo se canjea en una venta por menos de su valor, lo no usado va a breakage en ese momento (el cupón es de un solo uso).
   - Un canje fuera de una venta no asienta (regla previa del puente): ese pasivo queda abierto. ¿Qué hacer con él?

## Decisiones del responsable 2026-11-19

- **CRM-002 «solo direcciones»** — `432c4915`.
  - `order_addresses` del cliente queda sin calle, números, colonia, referencias ni coordenadas; se conservan código postal, municipio y estado.
  - Se conservan el contacto del pedido, prospectos, cotizaciones, notas del CRM y colas de WhatsApp.
  - **Conflicto, sin aplicar:** `delivery_orders.direccion` (repartos legacy) lo congela el trinquete de SDLC-ORD-003 (`tests/architecture/test_orders_single_pipeline_ratchet.py`, «sólo puede encoger»). ¿Se exceptúa ese trinquete para anonimizar, o la dirección se borra cuando se retire el pipeline legacy?
  - Prueba: `tests/integration/crm43/test_sdlc_crm_002_order_addresses.py` (falló antes del arreglo).
- **Cupones en hora local** — `602f3088`. «Sí»: hora local en el POS y en el barrido.
  - Una sola regla: `backend/domain/commercial_instruments/policies/coupon_validity_policy.py`, que usan el POS (`customer_benefits_query`), la reserva (`ValidateAndReserveCouponUseCase`) y el barrido (`ExpireCouponsUseCase`).
  - La zona sale de `branch_profiles.timezone`, y si no hay, de `company_profiles.default_timezone`, con el mismo lector que el reloj de RR. HH. (`coupon_clock.py`). Sin configuración usa `America/Mexico_City`.
  - **A confirmar:**
    - Que el valor por defecto `America/Mexico_City` sea el correcto.
    - El barrido no es por sucursal y usa la zona de la empresa: si dos sucursales tienen zonas distintas, la caducidad sigue la de la empresa.
  - Pruebas: `tests/integration/loyalty/test_sdlc_loy_001_coupon_expiry.py` (cupón «válido hasta hoy» a las 19:00 locales, en el barrido y en el POS; fallaban antes del arreglo).
- **CxC del fusionado al superviviente** — `faad9b02`. «Sí».
  - El nuevo `TransferCustomerReceivablesUseCase` (Finanzas) cambia el cliente de cada CxC abierta y de su documento financiero.
  - Registra una póliza balanceada por CxC: Dr Clientes (superviviente) / Cr Clientes (fusionado), en la misma cuenta de clientes del perfil SALE.
  - El mayor distingue al cliente por la dimensión `customer_id` del renglón, no por subcuenta: el saldo total de la cuenta no cambia, solo su reparto por cliente.
  - Queda `RECEIVABLE_TRANSFERRED` en la auditoría de Finanzas. Después, el perfil de crédito del fusionado se cierra.
  - Si Finanzas no puede asentar (sin catálogo o sin perfil), la fusión se rechaza completa.
  - Nota: `finance_service.registrar_asiento()` y `financial_event_log`, que cita CLAUDE.md, no existen en `backend/`; la vía canónica es `PostingEngine` + la auditoría de Finanzas, igual que el castigo de CxC.
  - Pruebas: `test_sdlc_crm_001_merge_credit_loyalty.py::TestCredit` (saldo 300; falló antes del arreglo) y el rechazo sin catálogo. `test_audit_d9f2bca_coherence.py::test_survivor_counts_the_merged_customers_debt` ahora siembra el catálogo, como la app al abrir.
- **Cupones con pasivo** — `f16220c7`. «Sí»: el cupón crea pasivo al emitirse.
  - Va por el puente Fidelidad→Finanzas existente (`finance_posting.py`), con el `CommercialInstrumentProcessor` y el perfil contable PROMOTIONAL_COUPON:

    | Momento | Asiento |
    |---|---|
    | Emisión de un cupón de valor fijo | Dr 4203 / Cr 2134 |
    | Canje en venta | Dr 2134 / Cr 4201 (el descuento que cargó la venta) |
    | Parte que el canje no usó, y cupón caducado | Dr 2134 / Cr 7110 (breakage) |
    | Cupón cancelado | Retira el reconocimiento: Dr 2134 / Cr 4203 |

  - La política (`commercial_instrument_posting_policy.py`) ahora permite reconocer como pasivo el cupón promocional cuando se pide explícitamente; la base por omisión no cambia.
  - Sin cambios: los cupones de porcentaje (no tienen importe al emitirse) y los financiados por proveedor (cuenta por cobrar 1135).
  - Prueba: `tests/integration/loyalty/test_sdlc_loy_001_coupon_liability.py`, 7 casos con pólizas cuadradas e idempotencia. Antes del arreglo fallaban 3: emisión, remanente y caducidad.

### Pruebas tras las decisiones del 2026-11-19

Todas las corridas son sobre `85f1a495`.

| Corrida | Resultado |
|---|---|
| CRM, clientes, privacidad, crédito, fidelidad y cupones (`tests/integration/{crm43,customers,customer_privacy,customer_credit,loyalty}` + `tests/unit/{customers,customer_privacy,customer_credit,loyalty,commercial_instruments}`) | 1023 passed |
| Finanzas (`tests/integration/finance` + `tests/unit/finance`) | 391 passed |
| POS (`tests/integration/sales`, `test_sales_checkout_settles_everything.py`, `test_sales_pos_checkout_end_to_end.py`) | 184 passed, 2 xfailed (lista de fallas conocidas) |
| `tests/architecture`: 96 archivos del área, uno por uno, con tope de 600 s | 0 failed |

Sobre la corrida de `tests/architecture`:
- Incluye `test_known_failures_only_shrink.py`, `test_standalone_migrations_registered.py`, `test_orders_single_pipeline_ratchet.py` y las guardias de clientes, fidelidad, finanzas, SQL, UUID y Decimal.
- Los únicos xfailed son de la lista de fallas conocidas.
- `customers_crm_guardrails.py` no contiene pruebas: es un módulo auxiliar.
- No se agregó nada a `known_failures.txt` y no hubo migraciones.
- **Corrida lenta:** `tests/architecture/test_uuidv7_cutover_protection.py` tardó 11 h 08 min (3 passed, 1 xfailed). No sé por qué tardó tanto: la suspensión del equipo o los procesos pytest huérfanos de la primera corrida son posibles causas, ninguna comprobada.
- **No verificado:** no se corrió `tests/architecture` completo después de las decisiones del 2026-11-19; solo los 96 archivos del área, uno por uno.

## Decisiones del responsable 2026-11-20

- **Cuentas de cupones 2134 / 4203 / 7110** — «Sí». Ya estaban así en `f16220c7`; no hubo cambio de código.
- **Canje de cupón solo dentro de una venta** — `3373ecdc`. «Siempre se hace el canje dentro de una venta».
  - `CouponInstance.confirm_redemption` rechaza con motivo un apartado sin venta. Antes reventaba con un error sin manejar al registrar el canje.
  - El único llamador vivo es el POS al completar la venta (`loyalty/integrations/sales_events.py`).
  - Prueba: `test_sdlc_loy_001_coupon_liability.py::test_a_coupon_can_only_be_redeemed_inside_a_sale`. Falló antes del arreglo; también verifica que el canje dentro de una venta asienta contra 2134.
- **Límite al fusionar dos clientes con perfil** — `0aacbb9d`. «Se revisa».
  - Los límites no se suman: el superviviente conserva el suyo.
  - Su `review_at` queda en la fecha de la fusión. Es el mismo marcador que ya dispara la alerta «Revisión periódica pendiente» en la bandeja de crédito.
  - La auditoría de crédito registra `CUSTOMER_CREDIT_LIMIT_REVIEW_REQUIRED` con ambos límites.
  - **A confirmar:** ninguna acción existente limpia `review_at` al revisar un perfil AUTHORIZED. La alerta sigue visible hasta que se cambie esa fecha, igual que con la revisión periódica de hoy.
  - Prueba: `test_sdlc_crm_001_merge_credit_loyalty.py::test_both_profiles_keep_the_survivor_limit_and_flag_it_for_review` (límites 2000 y 5000; falló antes del arreglo).
- **Retirar el flujo legacy de `delivery_orders`** — «Elimina flujo legacy». **BLOQUEADO**: tres flujos vivos no tienen reemplazo canónico conectado. No construí ninguno; no hubo código ni migración. El censo (`git grep delivery_orders|delivery_cut_items`, sin pruebas, documentos ni migraciones) coincide con el plan de corte de `docs/sdlc/items/SDLC-ORD-003/decision.md`:

  | Flujo | Dónde | Estado y por qué no se retira |
  |---|---|---|
  | Ajuste de peso por WhatsApp («aceptar/rechazar ajuste») | `whatsapp_service/erp/adjustment_approval.py:50-178`; lo llama `whatsapp_service/router/message_router.py:220` | VIVO. Lee `delivery_orders`/`delivery_items` y escribe `total` y `adjustment_pending`. El ERP ya tiene `AcceptCustomerAdjustmentUseCase`/`RejectCustomerAdjustmentUseCase` sobre `customer_orders` (`catch_weight_use_cases.py`), pero el microservicio no está conectado (paso 4 del plan de ORD-003, SDLC-WA-029). Además, los pedidos de WhatsApp aún no nacen en `customer_orders` (SDLC-WA-003/021, bloqueados). |
  | Sincronización de estado de un pedido de WhatsApp | `whatsapp_service/router/delivery_router.py:204` (`POST /api/delivery/orders/status`) | VIVO. Busca `venta_id` en `delivery_orders` y actualiza `ventas.estado` (legacy). No hay equivalente canónico mientras el pedido de WhatsApp viva en `ventas`/`pendiente_wa` (SDLC-WA-003/021). |
  | Resumen de entregas en el expediente del cliente | `backend/application/customers/queries/customer_delivery_summary_query.py:67-77`, consumido por `customer_360_query_service.py:211` | VIVO. Lee por `cliente_id` legacy. Pasarlo a `customer_orders` exige el puente `clientes`/`customers` de SDLC-CRM-003, que está en ESPERA por SDLC-WA-003 (paso 2 del plan). |
  | Liquidación legacy de repartidores | `backend/application/use_cases/settle_delivery_driver_use_case.py`, `backend/application/queries/driver_settlement_query_service.py` | Código muerto: solo lo llama `tests/integration/test_delivery_cut_uuid_relationships.py`. Se puede retirar ya (es SDLC-CORE-005, paso 5); no lo toqué para no mezclar ítems. |

  - Mientras tanto, `delivery_orders.direccion` sigue sin anonimizarse; el trinquete de ORD-003 sigue sin excepciones.
  - **Pregunta:** ¿se desbloquean primero SDLC-WA-003/021 (pedido de WhatsApp a `customer_orders`) y SDLC-WA-029 (ajustes por los casos de uso canónicos), o se acepta retirar ya solo el código muerto (SDLC-CORE-005) y dejar la tabla hasta entonces?
- **Pruebas tras las decisiones del 2026-11-20:**
  - `tests/integration/{crm43,customer_credit,loyalty}` + `tests/unit/{customer_credit,commercial_instruments,loyalty}`: 677 passed.
  - Guardias de arquitectura afectadas (Decimal en crédito, contrato y UoW de Fidelidad, trinquete ORD-003, fallas conocidas, migraciones registradas): ver el commit.
  - No se agregó nada a `known_failures.txt`; no hubo migraciones (rango 404–406 sin usar).

## Decisiones del responsable 2026-11-21

- **Marcar revisado un crédito** — `cd18b010`. «Sí».
  - El nuevo `MarkCustomerCreditReviewedUseCase` usa el permiso existente `CLIENTES.credito.revisar`. La migración 314 ya lo siembra a los roles con gestión de crédito, así que no hubo migración nueva.
  - Limpia `review_at`, que guarda tanto la marca de una fusión como la de la revisión periódica, y la bandeja deja de mostrar «Revisión periódica pendiente».
  - Registra `CUSTOMER_CREDIT_MARKED_REVIEWED` en `customer_credit_audit_log` con quién, cuándo y el límite vigente.
  - La acción «Marcar revisado» de la pantalla de perfiles de crédito (`credit_pages.py`) se habilita solo para un crédito vigente con marca.
  - Pruebas en `test_sdlc_crm_001_merge_credit_loyalty.py::TestMarkCreditReviewed`, que fallaban antes del arreglo:
    - la alerta desaparece tras una fusión;
    - también tras una revisión periódica;
    - el cajero sin permiso recibe `PERMISSION_DENIED`.
- **Retiro de `delivery_orders`** — «Desbloquea primero WA-003, WA-021 y WA-029». No se tocó nada en este lote.
  - SDLC-CRM-002 queda con `delivery_orders.direccion` sin anonimizar hasta que se construyan esos tres ítems y se retire el flujo legacy.
  - Los flujos vivos y el código muerto están listados en la sección del 2026-11-20.
- **Pruebas tras las decisiones del 2026-11-21:**

  | Corrida | Resultado |
  |---|---|
  | `tests/integration/{crm43,customer_credit}` + `tests/unit/{customer_credit,customers}` | 318 passed |
  | `tests/unit/test_customers_crm_ui_workspace.py` + `test_customers_crm_directory_pages.py` (pantallas de crédito) | 36 passed |
  | 7 guardias de arquitectura de clientes/CRM, incluida `test_known_failures_only_shrink.py` | 10 passed |

  No se agregó nada a `known_failures.txt` y no hubo migraciones.

