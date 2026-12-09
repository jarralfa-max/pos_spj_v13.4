
# backend/infrastructure/db/migrations/engine.py — SPJ POS v12 (antes migrations/engine.py; SDLC-CORE-008)
# ── Motor de Migraciones ──────────────────────────────────────────────────────
# Ejecuta todas las migraciones en orden garantizado.
# Idempotente: usa CREATE TABLE IF NOT EXISTS y ALTER TABLE seguro.
# Registra cada migración ejecutada en la tabla schema_migrations.
import importlib
import logging, sqlite3
from collections import namedtuple
logger = logging.getLogger("spj.migrations")


class MigrationExecutionError(RuntimeError):
    """A mandatory migration or its durable completion record failed."""


class MigrationImportError(MigrationExecutionError):
    """A registered migration cannot be imported."""


class MigrationContractError(MigrationExecutionError):
    """A registered migration has no callable run/up entry point."""

# Named tuple so MIGRATIONS entries have a .version attribute
_Migration = namedtuple("_Migration", ["version", "module"])

# Orden estricto de ejecución — NO reordenar
MIGRATIONS = [
    _Migration("000", "migrations.m000_base_schema"),
    _Migration("001", "migrations.m001_enterprise_ajustes"),
    _Migration("016",  "migrations.standalone.016_concurrency_events"),
    _Migration("018",  "migrations.standalone.018_sync_industrial_extension"),
    _Migration("019",  "migrations.standalone.019_margin_protection"),
    _Migration("020",  "migrations.standalone.020_system_integrity"),
    _Migration("021",  "migrations.standalone.021_db_hardening"),
    _Migration("022",  "migrations.standalone.022_industrial_hardening"),
    _Migration("023",  "migrations.standalone.023_enterprise_upgrade"),
    _Migration("024",  "migrations.standalone.024_enterprise_blocks_5_8"),
    _Migration("025",  "migrations.standalone.025_sync_batch_log"),
    _Migration("026",  "migrations.standalone.026_final_structural_hardening"),
    _Migration("027",  "migrations.standalone.027_inventory_hardening"),
    _Migration("028",  "migrations.standalone.028_sales_transaction_hardening"),
    _Migration("029",  "migrations.standalone.029_reversals_hardening"),
    _Migration("030",  "migrations.standalone.030_recetas_industriales"),
    _Migration("032",  "migrations.standalone.032_bi_tables"),
    _Migration("033",  "migrations.standalone.033_demand_forecast"),
    _Migration("035",  "migrations.standalone.035_finance_erp"),
    _Migration("036",  "migrations.standalone.036_whatsapp_rasa"),
    _Migration("037",  "migrations.standalone.037_product_images"),
    _Migration("039",  "migrations.standalone.039_branch_products"),
    _Migration("040",  "migrations.standalone.040_qr_reception"),
    _Migration("041",  "migrations.standalone.041_notification_inbox"),
    _Migration("042",  "migrations.standalone.042_whatsapp_multicanal"),
    _Migration("043",  "migrations.standalone.043_price_history"),
    _Migration("044",  "migrations.standalone.044_cotizaciones"),
    _Migration("045",  "migrations.standalone.045_performance_indexes"),
    _Migration("046",  "migrations.standalone.046_comisiones_happy_hour"),
    _Migration("047",  "migrations.standalone.047_v13_schema"),
    _Migration("048",  "migrations.standalone.048_v131_hardening"),
    _Migration("049",  "migrations.standalone.049_v134_intelligent_erp"),
    _Migration("050",  "migrations.standalone.050_wa_integration"),
    _Migration("051",  "migrations.standalone.051_fix_kpi_snapshots"),
    _Migration("052",  "migrations.standalone.052_financial_event_log"),
    _Migration("053",  "migrations.standalone.053_meat_production_tables"),
    _Migration("054",  "migrations.standalone.054_sync_improvements_orphan"),
    _Migration("055",  "migrations.standalone.055_inventario_compat"),
    _Migration("056",  "migrations.standalone.056_print_job_log"),
    _Migration("057",  "migrations.standalone.057_loyalty_ledger_unificado"),
    _Migration("058",  "migrations.standalone.058_scan_event_log"),
    _Migration("059",  "migrations.standalone.059_plan_cuentas"),
    _Migration("061",  "migrations.standalone.061_fix_finanzas_schema"),
    _Migration("062",  "migrations.standalone.062_bi_analytics_tables"),
    _Migration("063",  "migrations.standalone.063_audit_log_table"),
    _Migration("064",  "migrations.standalone.064_fix_missing_columns"),
    _Migration("065",  "migrations.standalone.065_performance_indexes_views"),
    _Migration("066",  "migrations.standalone.066_unificar_esquema_recetas"),
    _Migration("067",  "migrations.standalone.067_meat_erp_improvements"),
    _Migration("068",  "migrations.standalone.068_fix_branch_inventory_unique"),
    _Migration("069",  "migrations.standalone.069_delivery_weight_reservation"),
    _Migration("070",  "migrations.standalone.070_delivery_enterprise_lifecycle"),
    _Migration("071",  "migrations.standalone.071_compras_condicion_pago"),
    _Migration("072",  "migrations.standalone.072_condicion_pago_check"),
    _Migration("073",  "migrations.standalone.073_temp_purchase_drafts"),
    _Migration("074",  "migrations.standalone.074_compras_archivo_adjunto"),
    _Migration("075",  "migrations.standalone.075_plantillas_compra"),
    _Migration("076",  "migrations.standalone.076_purchase_requests"),
    _Migration("077",  "migrations.standalone.077_ordenes_compra_erp"),
    _Migration("078",  "migrations.standalone.078_compras_po_link"),
    _Migration("079",  "migrations.standalone.079_proveedores_condicion_pago"),
    _Migration("081",  "migrations.standalone.081_wa_queue_backoff"),
    _Migration("082",  "migrations.standalone.082_treasury_tables"),
    _Migration("083",  "migrations.standalone.083_financial_traceability_tables"),
    _Migration("084",  "migrations.standalone.084_capital_movements"),
    _Migration("085",  "migrations.standalone.085_product_type_flags"),
    _Migration("086",  "migrations.standalone.086_whatsapp_order_sales_columns"),
    _Migration("087",  "migrations.standalone.087_whatsapp_sale_detail_columns"),
    _Migration("088",  "migrations.standalone.088_delivery_adjustment_approval"),
    _Migration("089",  "migrations.standalone.089_notification_inbox_dedupe_key"),
    _Migration("090",  "migrations.standalone.090_whatsapp_delivery_workflow_columns"),
    _Migration("091",  "migrations.standalone.091_scheduled_demand_events"),
    _Migration("092",  "migrations.standalone.092_loyalty_ledger_canonicalization"),
    _Migration("093",  "migrations.standalone.093_rrhh_payroll_traceability"),
    _Migration("094",  "migrations.standalone.094_rrhh_delivery_cleanup_schema"),
    _Migration("095",  "migrations.standalone.095_rrhh_identity_links"),
    _Migration("096",  "migrations.standalone.096_configuration_services_schema"),
    _Migration("098",  "migrations.standalone.098_canonical_inventory"),
    _Migration("099",  "migrations.standalone.099_archive_legacy_inventory_sources"),
    _Migration("100",  "migrations.standalone.100_inventory_movements_incremental_columns"),
    _Migration("101",  "migrations.standalone.101_entity_uuid_columns"),
    _Migration("102",  "migrations.standalone.102_extended_uuid_columns"),
    _Migration("103",  "migrations.standalone.103_happy_hour_sucursal_uuid"),
    _Migration("104",  "migrations.standalone.104_rol_permisos_uuid_columns"),
    _Migration("105",  "migrations.standalone.105_movimientos_inventario"),
    _Migration("106",  "migrations.standalone.106_inventario_actual_branch"),
    _Migration("107",  "migrations.standalone.107_productos_costo_column"),
    _Migration("108",  "migrations.standalone.108_sync_inventory_stock"),
    _Migration("109",  "migrations.standalone.109_delivery_driver_cuts_schema"),
    _Migration("110",  "migrations.standalone.110_delivery_status_english"),
    _Migration("111",  "migrations.standalone.111_qr_containers_schema"),
    _Migration("112",  "migrations.standalone.112_card_schema_reconciliation"),
    _Migration("113",  "migrations.standalone.113_raffle_subsystem"),
    _Migration("114",  "migrations.standalone.114_anticipos_schema"),
    _Migration("115",  "migrations.standalone.115_security_lock_and_canonical_kpi_schema"),
    _Migration("116",  "migrations.standalone.116_roles_uuidv7_identity"),
    _Migration("117",  "migrations.standalone.117_finance_bounded_context_schema"),
    _Migration("118",  "migrations.standalone.118_hr_bounded_context_schema"),
    _Migration("119",  "migrations.standalone.119_supplier_bounded_context_schema"),
    _Migration("120",  "migrations.standalone.120_procurement_bounded_context_schema"),
    _Migration("121",  "migrations.standalone.121_inventory_bounded_context_schema"),
    _Migration("122",  "migrations.standalone.122_inventory_lots_schema"),
    _Migration("123",  "migrations.standalone.123_inventory_cold_chain_schema"),
    _Migration("124",  "migrations.standalone.124_inventory_reservations_schema"),
    _Migration("126",  "migrations.standalone.126_inventory_counts_schema"),
    _Migration("127",  "migrations.standalone.127_inventory_adjustments_schema"),
    _Migration("128",  "migrations.standalone.128_inventory_quarantine_schema"),
    _Migration("130",  "migrations.standalone.130_inventory_traceability_schema"),
    _Migration("131",  "migrations.standalone.131_inventory_replenishment_schema"),
    _Migration("132",  "migrations.standalone.132_inventory_sync_schema"),
    _Migration("133",  "migrations.standalone.133_inventory_notifications_schema"),
    _Migration("134",  "migrations.standalone.134_inventory_canonical_cutover"),
    _Migration("135",  "migrations.standalone.135_inventory_labels_schema"),
    _Migration("136",  "migrations.standalone.136_products_bounded_context_schema"),
    _Migration("137",  "migrations.standalone.137_products_units_catch_weight_schema"),
    _Migration("138",  "migrations.standalone.138_products_internal_stage"),
    _Migration("139",  "migrations.standalone.139_products_barcodes_schema"),
    _Migration("140",  "migrations.standalone.140_products_quality_shelf_life_schema"),
    _Migration("141",  "migrations.standalone.141_products_recipes_schema"),
    _Migration("142",  "migrations.standalone.142_products_yield_profiles_schema"),
    _Migration("143",  "migrations.standalone.143_products_cutting_schemes_schema"),
    _Migration("144",  "migrations.standalone.144_products_bundles_schema"),
    _Migration("145",  "migrations.standalone.145_products_branch_assortment_schema"),
    _Migration("146",  "migrations.standalone.146_products_external_catalogs_schema"),
    _Migration("147",  "migrations.standalone.147_products_notifications_schema"),
    _Migration("148",  "migrations.standalone.148_products_backfill_from_legacy"),
    _Migration("149",  "migrations.standalone.149_pricing_bounded_context_schema"),
    _Migration("150",  "migrations.standalone.150_pricing_backfill_from_legacy"),
    _Migration("151",  "migrations.standalone.151_pricing_cost_tracked_quantity"),
    _Migration("152",  "migrations.standalone.152_products_recipes_backfill_from_legacy"),
    _Migration("153",  "migrations.standalone.153_products_yields_backfill_from_legacy"),
    _Migration("154",  "migrations.standalone.154_transfers_bounded_context_schema"),
    _Migration("155",  "migrations.standalone.155_products_seed_base_units"),
    _Migration("156",  "migrations.standalone.156_products_code_generation"),
    _Migration("157",  "migrations.standalone.157_product_categories"),
    _Migration("158",  "migrations.standalone.158_product_brands"),
    _Migration("159",  "migrations.standalone.159_product_attributes"),
    _Migration("160",  "migrations.standalone.160_product_variants"),
    _Migration("161",  "migrations.standalone.161_product_images"),
    _Migration("162",  "migrations.standalone.162_recipe_version_creator"),
    _Migration("163",  "migrations.standalone.163_yield_version_creator"),
    _Migration("164",  "migrations.standalone.164_product_import_staging"),
    _Migration("165",  "migrations.standalone.165_products_profile_pk_notnull"),
    _Migration("166",  "migrations.standalone.166_product_categories_backfill_from_legacy"),
    _Migration("167",  "migrations.standalone.167_products_category_id_backfill"),
    _Migration("168",  "migrations.standalone.168_replenishment_reorder_from_stock_minimo"),
    _Migration("169",  "migrations.standalone.169_species_catalog_seed"),
    _Migration("170",  "migrations.standalone.170_pos_barcodes_images_backfill_from_legacy"),
    _Migration("171",  "migrations.standalone.171_logistics_bounded_context_schema"),
    _Migration("172",  "migrations.standalone.172_logistics_loading_authorizations"),
    _Migration("173",  "migrations.standalone.173_logistics_shipment_photos"),
    _Migration("174",  "migrations.standalone.174_losses_bounded_context_schema"),
    _Migration("175",  "migrations.standalone.175_cash_register_bounded_context_schema"),
    _Migration("176",  "migrations.standalone.176_cash_register_configuration_schema"),
    _Migration("177",  "migrations.standalone.177_compras_logistica_canonical_permissions"),
    _Migration("178",  "migrations.standalone.178_proveedores_bloqueo_financiero"),
    _Migration("179",  "migrations.standalone.179_inventario_canonical_permissions"),
    _Migration("180",  "migrations.standalone.180_inventory_warehouse_location_capacity"),
    _Migration("181",  "migrations.standalone.181_customers_crm_bounded_context_schema"),
    _Migration("182",  "migrations.standalone.182_crm_bounded_context_schema"),
    _Migration("183",  "migrations.standalone.183_crm_opportunities_schema"),
    _Migration("184",  "migrations.standalone.184_inventory_cold_chain_resolution"),
    _Migration("185",  "migrations.standalone.185_crm_activities_schema"),
    _Migration("186",  "migrations.standalone.186_customer_service_bounded_context_schema"),
    _Migration("187",  "migrations.standalone.187_meat_processing_bounded_context_schema"),
    _Migration("188",  "migrations.standalone.188_customer_credit_bounded_context_schema"),
    _Migration("189",  "migrations.standalone.189_customer_privacy_bounded_context_schema"),
    _Migration("190",  "migrations.standalone.190_crm_segmentation_bounded_context_schema"),
    _Migration("191",  "migrations.standalone.191_customers_data_quality_bounded_context_schema"),
    _Migration("192",  "migrations.standalone.192_customers_sale_activity_projection"),
    _Migration("193",  "migrations.standalone.193_customers_legacy_customer_bridge"),
    _Migration("194",  "migrations.standalone.194_crm_automation_rules_schema"),
    _Migration("195",  "migrations.standalone.195_crm_sync_conflicts_schema"),
    _Migration("196",  "migrations.standalone.196_customer_credit_profile_backfill"),
    _Migration("197",  "migrations.standalone.197_customers_normalized_name_blocking_keys"),
    _Migration("198",  "migrations.standalone.198_sales_bounded_context_schema"),
    _Migration("199",  "migrations.standalone.199_sales_inventory_reservation_column"),
    _Migration("201",  "migrations.standalone.201_sales_payments_schema"),
    _Migration("202",  "migrations.standalone.202_sales_loyalty_redemption_column"),
    _Migration("203",  "migrations.standalone.203_sales_returns_schema"),
    _Migration("204",  "migrations.standalone.204_sales_invoice_requests_schema"),
    _Migration("205",  "migrations.standalone.205_purchase_returns_schema"),
    _Migration("206",  "migrations.standalone.206_installation_provisioning_schema"),
    _Migration("207",  "migrations.standalone.207_authentication_schema"),
    _Migration("208",  "migrations.standalone.208_settings_configuration_governance_schema"),
    _Migration("209",  "migrations.standalone.209_settings_company_branch_profile_schema"),
    _Migration("210",  "migrations.standalone.210_settings_workstation_schema"),
    _Migration("211",  "migrations.standalone.211_device_management_schema"),
    _Migration("212",  "migrations.standalone.212_print_routing_schema"),
    _Migration("213",  "migrations.standalone.213_scale_reader_diagnostics_schema"),
    _Migration("214",  "migrations.standalone.214_document_output_schema"),
    _Migration("215",  "migrations.standalone.215_marketing_campaigns_schema"),
    _Migration("216",  "migrations.standalone.216_document_numbering_schema"),
    _Migration("217",  "migrations.standalone.217_customer_display_schema"),
    _Migration("218",  "migrations.standalone.218_content_and_advertising_schema"),
    _Migration("219",  "migrations.standalone.219_integrations_schema"),
    _Migration("220",  "migrations.standalone.220_notifications_schema"),
    _Migration("221",  "migrations.standalone.221_feature_flags_schema"),
    _Migration("222",  "migrations.standalone.222_appearance_schema"),
    _Migration("223",  "migrations.standalone.223_offline_schema"),
    _Migration("224",  "migrations.standalone.224_configuracion_security_schema"),
    _Migration("225",  "migrations.standalone.225_loyalty_bounded_context_schema"),
    _Migration("226",  "migrations.standalone.226_orders_delivery_bounded_context_schema"),
    _Migration("227",  "migrations.standalone.227_loyalty_tiers_schema"),
    _Migration("228",  "migrations.standalone.228_loyalty_rewards_schema"),
    _Migration("229",  "migrations.standalone.229_loyalty_gamification_schema"),
    _Migration("230",  "migrations.standalone.230_loyalty_referrals_schema"),
    _Migration("231",  "migrations.standalone.231_loyalty_campaigns_schema"),
    _Migration("232",  "migrations.standalone.232_commercial_instruments_schema"),
    _Migration("233",  "migrations.standalone.233_commercial_instruments_vouchers_schema"),
    _Migration("234",  "migrations.standalone.234_loyalty_birthday_config_schema"),
    _Migration("235",  "migrations.standalone.235_sweepstakes_bounded_context_schema"),
    _Migration("236",  "migrations.standalone.236_loyalty_cards_bounded_context_schema"),
    _Migration("237",  "migrations.standalone.237_loyalty_card_templates_schema"),
    _Migration("238",  "migrations.standalone.238_loyalty_card_sheets_schema"),
    _Migration("239",  "migrations.standalone.239_loyalty_card_batches_schema"),
    _Migration("240",  "migrations.standalone.240_loyalty_card_print_jobs_schema"),
    _Migration("241",  "migrations.standalone.241_loyalty_digital_card_projections_schema"),
    _Migration("242",  "migrations.standalone.242_loyalty_fraud_cases_schema"),
    _Migration("243",  "migrations.standalone.243_whatsapp_bounded_context_schema"),
    _Migration("244",  "migrations.standalone.244_whatsapp_order_drafts_schema"),
    _Migration("245",  "migrations.standalone.245_whatsapp_quote_drafts_schema"),
    _Migration("246",  "migrations.standalone.246_whatsapp_delivery_requests_schema"),
    _Migration("247",  "migrations.standalone.247_whatsapp_handoff_requests_schema"),
    _Migration("248",  "migrations.standalone.248_meat_processing_preparation_execution_schema"),
    _Migration("249",  "migrations.standalone.249_meat_processing_packaging_schema"),
    _Migration("250",  "migrations.standalone.250_meat_processing_rework_schema"),
    _Migration("251",  "migrations.standalone.251_meat_processing_genealogy_schema"),
    _Migration("252",  "migrations.standalone.252_meat_processing_resources_schema"),
    _Migration("253",  "migrations.standalone.253_purchase_orders_payment_terms"),
    _Migration("254",  "migrations.standalone.254_forecasting_schema"),
    _Migration("255",  "migrations.standalone.255_sales_legacy_backfill"),
    _Migration("256",  "migrations.standalone.256_sales_unified_read_view"),
    _Migration("257",  "migrations.standalone.257_sale_lines_unified_read_view"),
    _Migration("258",  "migrations.standalone.258_recipes_reverse_reconstruction_allowed"),
    _Migration("259",  "migrations.standalone.259_price_list_created_by"),
    _Migration("260",  "migrations.standalone.260_seed_precios_permissions"),
    _Migration("261",  "migrations.standalone.261_supplier_contact_whatsapp"),
    _Migration("262",  "migrations.standalone.262_supplier_payment_terms_mode"),
    _Migration("263",  "migrations.standalone.263_suppliers_legacy_into_master"),
    _Migration("264",  "migrations.standalone.264_seed_address_search_integrations"),
    _Migration("265",  "migrations.standalone.265_repair_backfilled_recipe_types"),
    _Migration("266",  "migrations.standalone.266_seed_procurement_invoice_tolerances"),
    _Migration("267",  "migrations.standalone.267_orders_delivery_schema_drift"),
    _Migration("268",  "migrations.standalone.268_seed_pos_role_permissions"),
    _Migration("269",  "migrations.standalone.269_cutting_scheme_reverse_reconstruction"),
    _Migration("270",  "migrations.standalone.270_meat_processing_execution"),
    _Migration("271",  "migrations.standalone.271_seed_meat_processing_role_permissions"),
    _Migration("272",  "migrations.standalone.272_meat_processing_frozen_definition_and_real_reservations"),
    _Migration("273",  "migrations.standalone.273_costing_and_quality_contexts"),
    _Migration("274",  "migrations.standalone.274_revoke_processing_quality_decision_from_roles"),
    _Migration("275",  "migrations.standalone.275_processing_order_folio"),
    _Migration("276",  "migrations.standalone.276_meat_processing_production_plan"),
    _Migration("277",  "migrations.standalone.277_purchase_order_line_units"),
    _Migration("278",  "migrations.standalone.278_purchase_orders_award_supplier_unique"),
    _Migration("279",  "migrations.standalone.279_purchase_order_enterprise_fields"),
    _Migration("280",  "migrations.standalone.280_compra_en_origen_supplier_origin"),
    _Migration("281",  "migrations.standalone.281_receipt_line_order_link"),
    _Migration("282",  "migrations.standalone.282_direct_purchase_variable_weight"),
    _Migration("283",  "migrations.standalone.283_seed_compras_logistica_role_permissions"),
    _Migration("284",  "migrations.standalone.284_single_active_base_price_list"),
    _Migration("285",  "migrations.standalone.285_direct_purchase_fulfillment_mode"),
    _Migration("286",  "migrations.standalone.286_unit_conversion_fractional_receipt"),
    _Migration("287",  "migrations.standalone.287_purchase_order_weight_pricing"),
    _Migration("288",  "migrations.standalone.288_sales_commercial_folio"),
    _Migration("289",  "migrations.standalone.289_sales_returns_loyalty_seed"),
    _Migration("290",  "migrations.standalone.290_seed_loyalty_role_permissions"),
    _Migration("291",  "migrations.standalone.291_drop_legacy_loyalty_tables"),
    _Migration("292",  "migrations.standalone.292_loyalty_card_token_hash"),
    _Migration("293",  "migrations.standalone.293_loyalty_card_preprinted_assignment"),
    _Migration("294",  "migrations.standalone.294_loyalty_finance_bridge"),
    _Migration("295",  "migrations.standalone.295_loyalty_rules_engine"),
    _Migration("296",  "migrations.standalone.296_pos_coupons_vouchers"),
    _Migration("297",  "migrations.standalone.297_loyalty_rewards_birthdays"),
    _Migration("298",  "migrations.standalone.298_birthday_grants_text_year"),
    _Migration("299",  "migrations.standalone.299_price_list_status_integrity"),
    _Migration("300",  "migrations.standalone.300_logistics_qr_secret_to_secret_store"),
    _Migration("301",  "migrations.standalone.301_drop_dead_configuration_keys"),
    _Migration("302",  "migrations.standalone.302_seed_gerente_configuracion_permissions"),
    _Migration("303",  "migrations.standalone.303_configuration_governance_live"),
    _Migration("304",  "migrations.standalone.304_seed_role_permissions_permission"),
    _Migration("305",  "migrations.standalone.305_seed_module_feature_flags"),
    _Migration("306",  "migrations.standalone.306_seed_cash_register_role_permissions"),
    _Migration("307",  "migrations.standalone.307_seed_cash_register_catalogs"),
    _Migration("308",  "migrations.standalone.308_cash_difference_two_person_rule"),
    _Migration("309",  "migrations.standalone.309_seed_cash_cut_print_routes"),
    _Migration("310",  "migrations.standalone.310_seed_cash_difference_alert"),
    _Migration("311",  "migrations.standalone.311_backfill_cash_shift_business_date"),
    _Migration("312",  "migrations.standalone.312_seed_device_test_and_user_permissions"),
    _Migration("313",  "migrations.standalone.313_customer_display_media"),
    _Migration("314",  "migrations.standalone.314_seed_customers_crm_role_permissions"),
    _Migration("315",  "migrations.standalone.315_seed_service_level_policies"),
    _Migration("316",  "migrations.standalone.316_backfill_customer_sales_projection"),
    _Migration("317",  "migrations.standalone.317_crm_reminder_delivery"),
    _Migration("318",  "migrations.standalone.318_quotes_bounded_context"),
    _Migration("319",  "migrations.standalone.319_seed_quotes_role_permissions"),
    _Migration("320",  "migrations.standalone.320_grant_order_create_for_quote_conversion"),
    _Migration("321",  "migrations.standalone.321_lead_conversion_links"),
    _Migration("322",  "migrations.standalone.322_sla_pause_and_outcome"),
    _Migration("323",  "migrations.standalone.323_product_image_background_removal"),
    _Migration("324",  "migrations.standalone.324_seed_products_granular_permissions"),
    _Migration("325",  "migrations.standalone.325_drop_legacy_products_schema"),
    _Migration("326",  "migrations.standalone.326_product_meat_classification"),
    _Migration("327",  "migrations.standalone.327_cutting_bundle_version_creator"),
    _Migration("328",  "migrations.standalone.328_external_catalog_source_and_reviewer"),
    _Migration("329",  "migrations.standalone.329_products_settings_catalog"),
    _Migration("330",  "migrations.standalone.330_products_activation_requirements"),
    _Migration("331",  "migrations.standalone.331_product_whatsapp_outbox"),
    _Migration("332",  "migrations.standalone.332_finance_audit_d9f2bca"),
    _Migration("333",  "migrations.standalone.333_seed_finance_granular_permissions"),
    _Migration("334",  "migrations.standalone.334_procurement_audit_d9f2bca"),
    _Migration("335",  "migrations.standalone.335_hr_audit_cebf67a"),
    _Migration("336",  "migrations.standalone.336_seed_hr_granular_permissions"),
    _Migration("337",  "migrations.standalone.337_hr_pending_receipts_time_clock"),
    _Migration("338",  "migrations.standalone.338_software_updates"),
    _Migration("339",  "migrations.standalone.339_seed_software_update_permissions"),
    _Migration("340",  "migrations.standalone.340_backfill_credit_purchase_payables"),
    _Migration("341",  "migrations.standalone.341_sales_payment_voids"),
    _Migration("342",  "migrations.standalone.342_ticket_design_branding"),
    _Migration("343",  "migrations.standalone.343_meat_direct_transformation"),
    _Migration("344",  "migrations.standalone.344_sales_display_recovery"),
    _Migration("345",  "migrations.standalone.345_finance_born_clean_contract"),
    _Migration("346",  "migrations.standalone.346_loyalty_audit_968e0bc"),
    _Migration("347",  "migrations.standalone.347_permissions_audit_968e0bc"),
    _Migration("348",  "migrations.standalone.348_retire_legacy_rbac_tables"),
    _Migration("349",  "migrations.standalone.349_instrument_batches"),
    _Migration("350",  "migrations.standalone.350_replication_engine"),
    _Migration("351",  "migrations.standalone.351_organizational_structure"),
    _Migration("352",  "migrations.standalone.352_org_outbox_and_branch_profiles"),
    _Migration("353",  "migrations.standalone.353_user_role_assignments"),
    _Migration("354",  "migrations.standalone.354_device_enrollment"),
    _Migration("356",  "migrations.standalone.356_sale_payment_operation_id"),
    _Migration("357",  "migrations.standalone.357_seed_installation_reanchor_permission"),
    _Migration("358",  "migrations.standalone.358_cash_shift_version"),
    _Migration("359",  "migrations.standalone.359_cash_permissions_split"),
    _Migration("360",  "migrations.standalone.360_cash_deposit_confirmations"),
    _Migration("368",  "migrations.standalone.368_pos_foreign_resume_permission"),
    _Migration("374",  "migrations.standalone.374_whatsapp_unmatched_payments"),
    _Migration("380",  "migrations.standalone.380_fixed_assets_source_document_number"),
    _Migration("381",  "migrations.standalone.381_fixed_assets_suspension_months"),
    _Migration("384",  "migrations.standalone.384_sale_payment_reference_unique"),
    _Migration("385",  "migrations.standalone.385_single_processor_account"),
    _Migration("388",  "migrations.standalone.388_driver_cash_account"),
    _Migration("392",  "migrations.standalone.392_terminal_identity"),
    _Migration("396",  "migrations.standalone.396_losses_approval_threshold"),
    _Migration("397",  "migrations.standalone.397_seed_losses_role_permissions"),
    _Migration("400",  "migrations.standalone.400_sales_processed_operations"),
    _Migration("401",  "migrations.standalone.401_sales_cash_append_only"),
    _Migration("402",  "migrations.standalone.402_drop_cuentas_por_cobrar"),
    _Migration("407",  "migrations.standalone.407_session_idle_lock"),
    _Migration("411",  "migrations.standalone.411_retire_whatsapp_numeros"),
    _Migration("414",  "migrations.standalone.414_retire_legacy_asset_tables"),
    _Migration("415",  "migrations.standalone.415_seed_asset_granular_permissions"),
    _Migration("416",  "migrations.standalone.416_seed_asset_roles"),
    _Migration("419",  "migrations.standalone.419_bi_settings_and_alert_persistence"),
    _Migration("420",  "migrations.standalone.420_hr_supplier_schema_from_migrations"),
    _Migration("422",  "migrations.standalone.422_delivery_proof_and_driver_location"),
    _Migration("423",  "migrations.standalone.423_delivery_alerts_permission_grant"),
    _Migration("440",  "migrations.standalone.440_service_identities"),
    _Migration("441",  "migrations.standalone.441_whatsapp_channel_adjustment_response"),
    _Migration("442",  "migrations.standalone.442_whatsapp_channel_runtime_schema"),
    _Migration("450",  "migrations.standalone.450_assets_registry_schema"),
    _Migration("460",  "migrations.standalone.460_payment_intents"),
    _Migration("461",  "migrations.standalone.461_payment_provider_events"),
    _Migration("480",  "migrations.standalone.480_whatsapp_privacy_notice_registration"),
    _Migration("481",  "migrations.standalone.481_whatsapp_marketing_opt_out"),
    _Migration("482",  "migrations.standalone.482_processor_settlement"),
    _Migration("483",  "migrations.standalone.483_asset_file_limits"),
    _Migration("484",  "migrations.standalone.484_processor_fee_tariffs"),
    _Migration("485",  "migrations.standalone.485_security_outbox"),
    _Migration("486",  "migrations.standalone.486_processor_settlement_reconciliation"),
    _Migration("490",  "migrations.standalone.490_whatsapp_webhook_delivery_ledger"),
    _Migration("495",  "migrations.standalone.495_assets_audit_outbox"),
    _Migration("496",  "migrations.standalone.496_assets_custody_loans"),
    _Migration("497",  "migrations.standalone.497_assets_transfers"),
    _Migration("498",  "migrations.standalone.498_assets_maintenance"),
    _Migration("499",  "migrations.standalone.499_assets_meters_schedule"),
    _Migration("500",  "migrations.standalone.500_assets_work_order_asset_hold"),
    # SDLC-CORE-004: eran 172/173 de Inventario, fuera del motor desde 8aceb467 (números de Logística).
    _Migration("505",  "migrations.standalone.505_inventory_ledger_line_unit_id"),
    _Migration("506",  "migrations.standalone.506_storage_location_type"),
    # SDLC-CORE-004 (verificación 2026-12-08): 172/173 de Logística sombreadas en
    # bases migradas con la línea de Inventario del 2026-08-02. Se conserva (2026-12-09);
    # retirarla = run() vacío, NUNCA quitar esta entrada (ver MIGRATION_LOG).
    _Migration("507",  "migrations.standalone.507_logistics_172_173_reapply"),
    _Migration("525",  "migrations.standalone.525_product_price_revision"),
    _Migration("526",  "migrations.standalone.526_sales_outbox_attempts"),
    _Migration("527",  "migrations.standalone.527_sales_status_check"),
]

def _ensure_tracking_table(conn):
    # Ledger de migraciones: la identidad natural es `version` (única, inmutable).
    # Sin surrogate entero AUTOINCREMENT (REGLA CERO/REGLA 3: el id nunca se lee;
    # alineado con la definición born-clean de la migración 026).
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version     TEXT NOT NULL PRIMARY KEY,
            executed_at TEXT DEFAULT (datetime('now'))
        )""")
    conn.commit()

def _already_run(conn, version):
    r = conn.execute(
        "SELECT 1 FROM schema_migrations WHERE version=?", (version,)
    ).fetchone()
    return r is not None

def _mark_done(conn, version):
    conn.execute(
        "INSERT INTO schema_migrations(version) VALUES(?)", (version,))
    conn.commit()


def _rollback_after_failure(conn, error):
    try:
        conn.rollback()
    except Exception as rollback_error:
        error.add_note(f"Rollback also failed: {rollback_error}")
        logger.exception("Migration rollback failed; database must not be opened.")


def up(db_conn: sqlite3.Connection) -> None:
    try:
        _ensure_tracking_table(db_conn)
    except Exception as exc:
        error = MigrationExecutionError("Cannot initialize migration tracking.")
        _rollback_after_failure(db_conn, error)
        raise error from exc

    executed = 0
    for migration in MIGRATIONS:
        version = migration.version
        module_path = migration.module
        try:
            if _already_run(db_conn, version):
                continue
        except Exception as exc:
            error = MigrationExecutionError(f"Cannot read tracking for migration {version}.")
            _rollback_after_failure(db_conn, error)
            raise error from exc

        try:
            mod = importlib.import_module(module_path)
        except Exception as exc:
            error = MigrationImportError(f"Cannot import required migration {version}: {module_path}.")
            _rollback_after_failure(db_conn, error)
            raise error from exc

        fn = next((getattr(mod, name, None) for name in ("run", "up")
                   if callable(getattr(mod, name, None))), None)
        if fn is None:
            error = MigrationContractError(f"Migration {version} ({module_path}) requires callable run/up.")
            _rollback_after_failure(db_conn, error)
            raise error

        try:
            fn(db_conn)
            _mark_done(db_conn, version)
        except Exception as exc:
            error = MigrationExecutionError(f"Migration {version} ({module_path}) failed: {exc}")
            _rollback_after_failure(db_conn, error)
            logger.error("%s", error)
            raise error from exc
        logger.info("Migración %s ejecutada.", version)
        executed += 1

    if executed:
        logger.info("Migraciones completadas: %d ejecutadas.", executed)
    else:
        logger.info("Base de datos al día — sin migraciones pendientes.")

crear_tablas = up
aplicar_migraciones = up


def target_schema_version() -> int:
    """Esquema en que `up()` deja la base de una ESTACIÓN con este código.

    Sólo el carril SQLite (`MIGRATIONS`) cuenta; el carril PostgreSQL (`p001`…)
    migra el servidor central. Es la cifra del manifiesto de la versión
    (`database_schema.migrates_to`) y la regla es la MISMA con la que
    `sqlite_backup.database_schema_version()` lee la base de una estación
    (`backend/shared/schema_versions.py`).
    """
    from backend.shared.schema_versions import station_schema_version

    version = station_schema_version(m.version for m in MIGRATIONS)
    if version is None:
        raise RuntimeError("El carril SQLite no tiene migraciones numéricas.")
    return version


# ==============================================================================
# Carril PostgreSQL — servidor central (arquitectura híbrida, Slice 3; ADR-005)
# ==============================================================================
# Mismo contrato que el carril SQLite (lista explícita, `run(conn)`, idempotente,
# registro en `schema_migrations`), con dos garantías que PostgreSQL sí da:
#   * cada migración corre en SU transacción: si falla, su DDL se revierte
#     completo (PostgreSQL tiene DDL transaccional) y no queda a medias;
#   * un bloqueo consultivo impide que dos procesos (dos réplicas de la API, un
#     despliegue y un reinicio) migren a la vez.
# Las estaciones NO usan este carril: su base es SQLite y sigue el de arriba.

PG_MIGRATIONS = [
    _Migration("p001", "migrations.pg.p001_central_replication"),
    _Migration("p002", "migrations.pg.p002_aggregate_head_station"),
    _Migration("p003", "migrations.pg.p003_central_sales_inventory"),
    _Migration("p004", "migrations.pg.p004_central_cash_finance_credit_loyalty"),
    _Migration("p005", "migrations.pg.p005_central_org_units"),
    _Migration("p006", "migrations.pg.p006_device_provisioning"),
    _Migration("p007", "migrations.pg.p007_station_capabilities"),
    _Migration("p008", "migrations.pg.p008_central_security"),
    _Migration("p009", "migrations.pg.p009_central_device_nonces"),
]

#: Clave del bloqueo consultivo (constante arbitraria, estable entre versiones).
PG_MIGRATION_LOCK_KEY = 4_211_350_001


def up_postgresql(conn) -> int:
    """Aplica las migraciones pendientes del PostgreSQL central. Devuelve cuántas."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version     TEXT PRIMARY KEY,
                executed_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""")
        cur.execute("SELECT pg_advisory_lock(%s)", (PG_MIGRATION_LOCK_KEY,))
    conn.commit()
    ejecutadas = 0
    try:
        for migration in PG_MIGRATIONS:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM schema_migrations WHERE version = %s",
                            (migration.version,))
                ya = cur.fetchone() is not None
            conn.commit()
            if ya:
                continue
            try:
                mod = importlib.import_module(migration.module)
            except Exception as exc:
                raise MigrationImportError(
                    f"Cannot import required migration {migration.version}: "
                    f"{migration.module}.") from exc
            fn = next((getattr(mod, name, None) for name in ("run", "up")
                       if callable(getattr(mod, name, None))), None)
            if fn is None:
                raise MigrationContractError(
                    f"Migration {migration.version} ({migration.module}) requires callable run/up.")
            try:
                fn(conn)
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO schema_migrations (version) VALUES (%s)",
                                (migration.version,))
                conn.commit()
            except Exception as exc:
                error = MigrationExecutionError(
                    f"Migration {migration.version} ({migration.module}) failed: {exc}")
                _rollback_after_failure(conn, error)
                logger.error("%s", error)
                raise error from exc
            logger.info("Migración PostgreSQL %s ejecutada.", migration.version)
            ejecutadas += 1
    finally:
        try:
            conn.rollback()   # una transacción abortada impediría liberar el bloqueo
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (PG_MIGRATION_LOCK_KEY,))
            conn.commit()
        except Exception:   # la conexión cerrada libera el bloqueo de todos modos
            logger.exception("No se pudo liberar el bloqueo de migraciones de PostgreSQL.")
    return ejecutadas
