"""Temporary architecture debt allowlists for SPJ FASE 1.

Each dictionary stores current violations by file. The guardrail tests allow
the existing count and fail when a file introduces additional violations or a
new file starts violating a rule. Counts may be reduced as debt is removed.
"""

# Ratchet (Remediación F): contadores APRETADOS a la realidad actual. El total
# bajó de 371 a 187 tras las extracciones de fases previas + Remediación D
# (diálogos captura-only). test_sql_in_ui_ratchet exige igualdad exacta: agregar
# SQL en UI falla, y remover SQL obliga a bajar el contador aquí (sólo decrece).
# Módulos ya en 0 (retirados): finanzas_unificadas, productos, inventario_local,
# transferencias.
SQL_IN_UI_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban SQL directo en la UI en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

COMMIT_ROLLBACK_IN_UI_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban commit/rollback en la UI en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

SCHEMA_CHANGES_OUTSIDE_MIGRATIONS_ALLOWLIST = {
    # DDL canónico del bounded context financiero: UNA definición born-clean
    # ejecutada sólo por la migración 117 (FIN-ERP 2026-10-21: 51 tablas, sin
    # ALTER; la capa de "upgrade" de la auditoría d9f2bca se plegó al DDL base):
    'pos_spj_v13.4/backend/infrastructure/db/schema/finance_schema.py': 51,
    # Estado del puente Fidelidad → Finanzas (ejecutado solo por la migración 294):
    'pos_spj_v13.4/backend/infrastructure/db/schema/loyalty_finance_schema.py': 3,
    # Reglas de acumulación y combinación de beneficios (ejecutado solo por la 295):
    'pos_spj_v13.4/backend/infrastructure/db/schema/loyalty_rules_schema.py': 7,
    # Cumpleaños del cliente con consentimiento (ejecutado solo por la 297):
    'pos_spj_v13.4/backend/infrastructure/db/schema/customer_birthday_schema.py': 1,
    # SDLC-CORE-008 (decisión del responsable 2026-11-20): módulos de DDL
    # canónico que SÓLO ejecutan migraciones (verificado: ningún código de
    # producción fuera de `migrations/` llama a sus `create_*`; las demás
    # menciones son docstrings o constantes de nombres). Misma regla que
    # `finance_schema.py` arriba.
    'pos_spj_v13.4/backend/infrastructure/db/schema/account_recovery_schema.py': 1,
    'pos_spj_v13.4/backend/infrastructure/db/schema/appearance_schema.py': 4,
    'pos_spj_v13.4/backend/infrastructure/db/schema/authentication_schema.py': 1,
    'pos_spj_v13.4/backend/infrastructure/db/schema/branding_schema.py': 2,
    'pos_spj_v13.4/backend/infrastructure/db/schema/commercial_instruments_schema.py': 12,
    'pos_spj_v13.4/backend/infrastructure/db/schema/configuracion_security_schema.py': 2,
    'pos_spj_v13.4/backend/infrastructure/db/schema/costing_schema.py': 3,
    'pos_spj_v13.4/backend/infrastructure/db/schema/crm_schema.py': 24,
    'pos_spj_v13.4/backend/infrastructure/db/schema/customer_credit_schema.py': 4,
    'pos_spj_v13.4/backend/infrastructure/db/schema/customer_display_schema.py': 8,
    'pos_spj_v13.4/backend/infrastructure/db/schema/customer_privacy_schema.py': 7,
    'pos_spj_v13.4/backend/infrastructure/db/schema/customer_service_schema.py': 9,
    'pos_spj_v13.4/backend/infrastructure/db/schema/customers_crm_schema.py': 13,
    'pos_spj_v13.4/backend/infrastructure/db/schema/device_management_schema.py': 6,
    'pos_spj_v13.4/backend/infrastructure/db/schema/document_output_schema.py': 6,
    'pos_spj_v13.4/backend/infrastructure/db/schema/feature_flags_schema.py': 3,
    'pos_spj_v13.4/backend/infrastructure/db/schema/forecasting_schema.py': 4,
    'pos_spj_v13.4/backend/infrastructure/db/schema/hr_schema.py': 27,
    'pos_spj_v13.4/backend/infrastructure/db/schema/installation_schema.py': 2,
    'pos_spj_v13.4/backend/infrastructure/db/schema/integrations_schema.py': 4,
    'pos_spj_v13.4/backend/infrastructure/db/schema/loyalty_cards_schema.py': 13,
    'pos_spj_v13.4/backend/infrastructure/db/schema/loyalty_schema.py': 20,
    'pos_spj_v13.4/backend/infrastructure/db/schema/meat_processing_schema.py': 34,
    'pos_spj_v13.4/backend/infrastructure/db/schema/notifications_schema.py': 3,
    'pos_spj_v13.4/backend/infrastructure/db/schema/offline_schema.py': 2,
    # +2 (SDLC-ORD-007, lote 19): delivery_driver_locations y orders_delivery_settings,
    # ejecutados sólo por la migración 422. Integración ronda 2.
    'pos_spj_v13.4/backend/infrastructure/db/schema/orders_delivery_schema.py': 17,
    # +1 SDLC-PRICE-001 (lote 25): product_price_revision, ejecutado sólo por la
    # migración 525 (create_pricing_schema sólo lo llaman 149, 150, 259 y 525).
    # Integración ronda 4.
    'pos_spj_v13.4/backend/infrastructure/db/schema/pricing_schema.py': 10,
    'pos_spj_v13.4/backend/infrastructure/db/schema/procurement_schema.py': 39,
    'pos_spj_v13.4/backend/infrastructure/db/schema/products_schema.py': 54,
    'pos_spj_v13.4/backend/infrastructure/db/schema/quality_schema.py': 2,
    # SDLC-ASSET-010 (lote 22): registro base del EAM de Activos (5 tablas),
    # ejecutado sólo por la migración 450.
    'pos_spj_v13.4/backend/infrastructure/db/schema/assets_schema.py': 19,  # +4 SDLC-ASSET-011 (495), +2 SDLC-ASSET-014 (496), +1 SDLC-ASSET-015 (497), +5 SDLC-ASSET-016 (498), +2 SDLC-ASSET-017 (499)
    'pos_spj_v13.4/backend/infrastructure/db/schema/quotes_schema.py': 4,
    # +2 (SDLC-ARQ-IDEM-002/003, lote 12): sales_processed_operations y la nota de
    # columnas tardías; ejecutados sólo por las migraciones 356/400/401. Integración ronda 2.
    'pos_spj_v13.4/backend/infrastructure/db/schema/sales_schema.py': 11,
    'pos_spj_v13.4/backend/infrastructure/db/schema/settings_schema.py': 5,
    'pos_spj_v13.4/backend/infrastructure/db/schema/software_updates_schema.py': 2,
    'pos_spj_v13.4/backend/infrastructure/db/schema/supplier_schema.py': 16,
    'pos_spj_v13.4/backend/infrastructure/db/schema/sweepstakes_schema.py': 8,
    'pos_spj_v13.4/backend/infrastructure/db/schema/transfers_schema.py': 23,
    # Ejecutado sólo por migraciones del motor (243-245 y 442, que llama a
    # `migrations/whatsapp_runtime.py`); SDLC-WA-007: el microservicio ya no lo corre.
    'pos_spj_v13.4/backend/infrastructure/db/schema/whatsapp_schema.py': 19,
    # Bounded context de Inventario (INV-3+): DDL canónico ejecutado sólo por las
    # migraciones 121 (núcleo), 122 (lotes), 123 (cadena de frío), 124 (reservas),
    # 125 (transferencias), 126 (conteos), 127 (ajustes), 128 (cuarentena),
    # 129 (mermas), 130 (trazabilidad/genealogía), 131 (reposición: reglas +
    # sugerencias), 132 (offline-first: dispatch + cursor de sync) y 133
    # (notificaciones: rule + log).
    'pos_spj_v13.4/backend/infrastructure/db/schema/inventory_schema.py': 32,
    # Plan B: uuid_cutover es la herramienta excepcional de conservación de
    # datos (reescribe tablas por diseño); el migrador delivery añadió
    # delivery_outbox_events; born_clean_audit menciona CREATE TABLE en docstring.
    'pos_spj_v13.4/backend/infrastructure/db/uuid_cutover.py': 2,
    'pos_spj_v13.4/tools/born_clean_audit.py': 1,
    # PUR-13: modulos/compras_pro.py eliminado (era 9) — Compras es enterprise.
    'pos_spj_v13.4/scripts/seed_demo.py': 1,
    'pos_spj_v13.4/scripts/stress_test_concurrency.py': 1,
    'pos_spj_v13.4/security/rbac.py': 4,
    'pos_spj_v13.4/tests/conftest.py': 22,
    'pos_spj_v13.4/tests/test_bloque1_p0_fixes.py': 8,
    'pos_spj_v13.4/tests/test_credit_flow_refactor.py': 3,
    'pos_spj_v13.4/tests/test_db_connection_transaction.py': 1,
    'pos_spj_v13.4/tests/test_fase1_printer_styles.py': 3,
    'pos_spj_v13.4/tests/test_fase2_loyalty_scanner.py': 3,
    'pos_spj_v13.4/tests/test_fase_g_api_gateway.py': 10,
    'pos_spj_v13.4/tests/test_fase_g_concurrency.py': 7,
    'pos_spj_v13.4/tests/test_finance_remaining_fixes.py': 12,
    'pos_spj_v13.4/tests/test_finance_sub_services.py': 8,
    'pos_spj_v13.4/tests/test_loyalty_canonical_migration.py': 13,
    'pos_spj_v13.4/tests/test_new_services.py': 20,
    # SDLC-WA-048: test_wa_bridge.py (borrado), test_wa_parser.py y
    # test_wa_refactor.py (movidos a whatsapp_service/tests/ sobre el esquema
    # real de las migraciones) ya no crean tablas a mano.
}

HARDCODED_NUMERIC_DEFAULTS_IN_UI_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban valores numéricos de negocio fijos en la UI en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

PLAIN_PHONE_INPUTS_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban QLineEdit pelado para teléfonos en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

ENTITY_COMBO_MASS_LOADING_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban carga masiva de entidades en un QComboBox en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

HARDCODED_RELATIVE_PATHS_ALLOWLIST = {
    'pos_spj_v13.4/tests/test_fase0_finanzas_syntax.py': 3,
    'pos_spj_v13.4/tests/test_fase1_uiux_module_guards.py': 5,
    'pos_spj_v13.4/tests/test_loyalty_event_wiring_phase7.py': 3,
}

APPCONTAINER_PASSED_TO_SERVICES_ALLOWLIST = {
}

DEPRECATED_SERVICES_WITH_BUSINESS_LOGIC_ALLOWLIST = {
    # VACÍA. Sus entradas toleraban lógica de negocio en servicios obsoletos en archivos de
    # `modulos/`, `interfaz/` y `core/` que la reconstrucción borró, así que
    # se retiraron: una excepción concedida a un archivo inexistente no
    # protege nada y hace creer que la deuda sigue ahí.
    #
    # Vacía significa que la regla se cumple SIN excepciones. Si algo vuelve
    # a infringirla, la guardia lo dirá: esa es la señal que se buscaba.
}

# Remediación D — Diálogos que aún ejecutan lógica de persistencia/publicación.
# Contrato objetivo: un QDialog SOLO captura → DTO/Command; el módulo delega en
# un servicio. Cada entrada es "path::Clase" con las llamadas prohibidas que aún
# contiene. Este allowlist es un RATCHET: no se admiten entradas nuevas y, cuando
# un diálogo se limpia, su entrada DEBE retirarse (el test falla si queda obsoleta).
# Referencia: DEEP_AUDIT_ALL_MODULES §8 y §17 (Remediación D), test T8.
DIALOG_BUSINESS_LOGIC_ALLOWLIST = {
    # Vacío: ningún QDialog en modulos/, ui/ o interfaz/ ejecuta SQL/commit/
    # publish/asiento. El contrato queda enforced sin deuda tolerada.
}

# CRM-1 — Allowlist de excepciones LOCALES al bounded context nuevo
# (backend/domain|application/{customers,crm,customer_service,customer_credit,
# customer_privacy}/, backend/infrastructure/db/repositories/{...}/,
# frontend/desktop/modules/customers_crm/). A diferencia de los diccionarios
# anteriores (deuda heredada de legacy que se tolera hasta que baja), este
# allowlist es sobre código NUEVO: debe permanecer vacío siempre. Si algún
# archivo bajo esas rutas necesita una excepción a un guardrail
# (test_customers_crm_*), la excepción se agrega aquí con justificación y
# CRM-1's test_customers_crm_legacy_allowlist_is_empty.py debe seguir en verde
# sólo si el propio equipo decide tolerarla explícitamente — hoy son 0.
CUSTOMERS_CRM_MODULE_ALLOWLIST: dict[str, int] = {}

# CRM-1 — Lista de consumidores LEGACY de lógica de "cliente" fuera del
# bounded context canónico nuevo (ver docs/architecture/CRM_0_CUSTOMER_MASTER_AUDIT.md
# y tests/architecture/customers_crm_guardrails.py::LEGACY_CUSTOMER_FILES).
# Esto NO es una excepción a los guardrails de customers_crm — es el registro
# de qué archivos legacy siguen siendo la ruta de producción real hasta que
# CRM-21/CRM-22 migren sus consumidores y los retiren. Cada entrada debe
# desaparecer de aquí (no solo bajar de número) cuando el archivo se elimina.
# ASSET-1 — Allowlist de excepciones LOCALES al bounded context nuevo de
# Activos/EAM (backend/domain/assets/, backend/application/assets/,
# backend/infrastructure/db/repositories/assets/, frontend/desktop/modules/assets/).
# A diferencia de los diccionarios anteriores (deuda heredada de legacy que se
# tolera hasta que baja), este allowlist es sobre código NUEVO: debe
# permanecer vacío siempre. Ver tests/architecture/test_assets_legacy_allowlist_is_empty.py.
ASSETS_MODULE_ALLOWLIST: dict[str, int] = {}

CUSTOMERS_CRM_LEGACY_CONSUMERS = {
    # modulos/clientes.py, its four modulos/dialogs/cliente_*_dialog.py
    # split files (CRM-22), and core/services/cliente_query_service.py
    # (their only consumer) were all retired — see
    # docs/refactor/CRM-24_retiro_modulo_legacy.md. Card/loyalty (tarjetas)
    # and RFM segmentation had no replacement built (Fidelidad/BI's job,
    # not Customer Master's — see that doc's "Pendiente"). CRM-34 retired
    # core/services/cliente_service.py — zero production callers (its only
    # caller, the legacy DialogoCliente form, was already retired in
    # CRM-24; its one real capability, get_crm_loyalty_summary, is
    # redundant with LoyaltyCustomerSummaryQuery already wired into
    # Customer 360) — see docs/refactor/CRM-34_legacy_purge.md.
    # LOY-29 (2026-10-02) retiró create_customer_use_case.py (escribía la
    # tabla legacy tarjetas_fidelidad) y queries/customer_history_query_service.py
    # (leía loyalty_ledger): cero consumidores en producción.
    'pos_spj_v13.4/core/use_cases/cliente.py':
        'GestionarClienteUC (español). Fusionar con CreateCustomerUseCase '
        '(backend/application/use_cases/create_customer_use_case.py) en CRM-3.',
    'pos_spj_v13.4/repositories/cliente_repository.py':
        'Único repositorio real hoy. Base para CustomerRepository en '
        'backend/infrastructure/db/repositories/customers/ (CRM-3).',
    'pos_spj_v13.4/api/routers/clientes.py':
        'SQL directo, ruta paralela sin UC. Reescribir sobre UseCases/'
        'QueryServices canónicos (CRM-3/CRM-13).',
    'pos_spj_v13.4/application/services/customer_credit_service.py':
        'Validación de crédito en checkout, fuera de core/ y backend/. '
        'Migrar a backend/application/customer_credit (CRM-8).',
    'pos_spj_v13.4/backend/application/commands/customer_commands.py':
        'UpdateCustomerCommand aislado. Mover a backend/application/customers/'
        'commands (CRM-3).',
}
