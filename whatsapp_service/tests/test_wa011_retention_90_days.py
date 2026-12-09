"""SDLC-WA-011 — ajustes por decisiones del responsable (2026-12-08).

1. El texto de los mensajes se conserva 90 días por omisión; configurable
   (instancia WHATSAPP de Configuración → Integraciones, o entorno); inválido o
   ausente → 90. La media conserva su valor (7).
2. `wa_event_log` y `whatsapp_webhook_deliveries` se purgan por retención de
   90 días (configurable, mismo criterio): sólo lo vencido, por lotes,
   idempotente y con conteos en el evento de la purga. Las tablas se conservan.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

_ENV_VARS = ("WA_MESSAGE_RETENTION_DAYS", "WA_MEDIA_RETENTION_DAYS", "WA_LOG_RETENTION_DAYS")
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def clean_env(monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


def _policy():
    from whatsapp_service.config import settings

    return settings.get_message_retention_policy()


# ── Valores por omisión y configuración por entorno ──────────────────────────

def test_defaults_are_90_days_for_text_and_logs_and_media_keeps_7(clean_env):
    from whatsapp_service.domain.whatsapp.value_objects.message_retention_policy import (
        MessageRetentionPolicy,
    )

    policy = _policy()
    assert (policy.message_days, policy.log_days, policy.media_days) == (90, 90, 7)
    assert MessageRetentionPolicy() == policy


def test_configured_days_from_the_environment_are_respected(clean_env):
    clean_env.setenv("WA_MESSAGE_RETENTION_DAYS", "30")
    clean_env.setenv("WA_LOG_RETENTION_DAYS", "120")
    clean_env.setenv("WA_MEDIA_RETENTION_DAYS", "3")
    policy = _policy()
    assert (policy.message_days, policy.log_days, policy.media_days) == (30, 120, 3)


@pytest.mark.parametrize("raw", ["cero", "0", "-5", "1.5", "  ", "90 días"])
def test_invalid_or_blank_values_fall_back_to_90(clean_env, raw):
    clean_env.setenv("WA_MESSAGE_RETENTION_DAYS", raw)
    clean_env.setenv("WA_LOG_RETENTION_DAYS", raw)
    clean_env.setenv("WA_MEDIA_RETENTION_DAYS", raw)
    policy = _policy()
    assert (policy.message_days, policy.log_days, policy.media_days) == (90, 90, 7)


# ── Configuración persistente: instancia WHATSAPP de Integraciones ───────────

@pytest.fixture
def whatsapp_instance(tmp_path, clean_env):
    """Base temporal con la instancia WHATSAPP, creada y editada por los mismos
    casos de uso que usa Configuración → Integraciones."""
    from backend.application.configuracion.authorization import ConfiguracionActionAuthorizer
    from backend.application.use_cases.configuracion.integration_management_use_cases import (
        CreateIntegrationDefinitionUseCase, CreateIntegrationInstanceUseCase,
        UpdateIntegrationInstanceUseCase,
    )
    from backend.domain.integrations.enums import IntegrationCategory
    from backend.infrastructure.db.schema.integrations_schema import create_integrations_schema

    path = tmp_path / "erp.db"
    conn = sqlite3.connect(path)
    create_integrations_schema(conn)
    authz = ConfiguracionActionAuthorizer.permissive_for_tests()
    definition = CreateIntegrationDefinitionUseCase(conn, authorization=authz).execute(
        code="WHATSAPP", name="WhatsApp", category=IntegrationCategory.MESSAGING)
    instance = CreateIntegrationInstanceUseCase(conn, authorization=authz).execute(
        definition_id=definition.id, name="Canal")
    clean_env.setattr("whatsapp_service.config.settings.ERP_DB_PATH", str(path))
    clean_env.setenv("WA_INTEGRATION_INSTANCE_ID", instance.id)

    def configure(**config):
        UpdateIntegrationInstanceUseCase(conn, authorization=authz).execute(
            instance_id=instance.id, name="Canal", config=config)

    yield configure
    conn.close()


def test_instance_config_sets_the_days_and_takes_precedence_over_env(whatsapp_instance, clean_env):
    clean_env.setenv("WA_MESSAGE_RETENTION_DAYS", "30")
    clean_env.setenv("WA_LOG_RETENTION_DAYS", "30")
    whatsapp_instance(message_retention_days="180", log_retention_days="365")
    policy = _policy()
    assert (policy.message_days, policy.log_days) == (180, 365)


def test_instance_without_retention_config_uses_env_then_90(whatsapp_instance, clean_env):
    whatsapp_instance(meta_phone_id="123")
    assert _policy().message_days == 90
    clean_env.setenv("WA_MESSAGE_RETENTION_DAYS", "45")
    assert _policy().message_days == 45


def test_invalid_instance_value_falls_back_to_90(whatsapp_instance, clean_env, caplog):
    clean_env.setenv("WA_MESSAGE_RETENTION_DAYS", "30")
    whatsapp_instance(message_retention_days="noventa", log_retention_days="0")
    with caplog.at_level("WARNING", logger="wa.settings"):
        policy = _policy()
    assert (policy.message_days, policy.log_days) == (90, 90)
    assert any("message_retention_days" in r.getMessage() for r in caplog.records)


# ── Purga de cada tabla: sólo lo vencido ─────────────────────────────────────

def _erp_db():
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(":memory:")
    migrate_channel_schema(conn)
    return conn


def _service(store, erp, *, batch_size=500, **days):
    from whatsapp_service.application.message_retention_service import MessageRetentionService
    from whatsapp_service.domain.whatsapp.value_objects.message_retention_policy import (
        MessageRetentionPolicy,
    )
    from whatsapp_service.erp.events import WAEventEmitter

    return MessageRetentionService(
        conversation_db=store, erp_db=erp, events=WAEventEmitter(erp),
        policy=MessageRetentionPolicy(**days), batch_size=batch_size)


def _sqlite_text(days_ago, hours=0):
    return (NOW - timedelta(days=days_ago, hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def _iso_utc(days_ago):
    return (NOW - timedelta(days=days_ago)).isoformat()


def _iso_naive(days_ago):
    return (NOW - timedelta(days=days_ago)).replace(tzinfo=None).isoformat()


@pytest.fixture
def store(tmp_path):
    from whatsapp_service.state.conversation import ConversationStore

    conversation = ConversationStore(str(tmp_path / "ctx.sqlite"))
    yield conversation.db
    conversation.db.close()


def test_message_log_and_ai_intent_log_keep_89_days_and_drop_91(store):
    erp = _erp_db()
    for i, ts in enumerate((_sqlite_text(91), _sqlite_text(89), _sqlite_text(1))):
        store.execute("INSERT INTO message_log (id, message_id, phone, direction, content, timestamp)"
                      " VALUES (?,?,?,?,?,?)", (f"id-{i}", f"m-{i}", "+52", "in", "x", ts))
        erp.execute("INSERT INTO ai_intent_log (id, intent, created_at) VALUES (?,?,?)",
                    (f"ai-{i}", "pedido", ts))
    store.commit()
    erp.commit()

    result = _service(store, erp).purge(now=NOW)

    assert result["message_log"] == 1 and result["ai_intent_log"] == 1
    assert sorted(r[0] for r in store.execute("SELECT message_id FROM message_log")) == ["m-1", "m-2"]
    assert sorted(r[0] for r in erp.execute("SELECT id FROM ai_intent_log")) == ["ai-1", "ai-2"]


def test_wa_event_log_drops_only_expired_events_in_every_timestamp_format(store):
    erp = _erp_db()
    rows = {
        "viejo-sqlite": _sqlite_text(100), "viejo-iso-local": _iso_naive(95),
        "viejo-iso-utc": _iso_utc(91),
        "vigente-sqlite": _sqlite_text(89), "vigente-iso-local": _iso_naive(10),
        "vigente-iso-utc": _iso_utc(1), "sin-fecha": None,
    }
    for event_id, ts in rows.items():
        erp.execute("INSERT INTO wa_event_log (id, event_type, data_json, timestamp) VALUES (?,?,?,?)",
                    (event_id, "PEDIDO_CREADO", "{}", ts))
    erp.commit()

    result = _service(store, erp).purge(now=NOW)

    assert result["wa_event_log"] == 3
    left = {r[0] for r in erp.execute(
        "SELECT id FROM wa_event_log WHERE event_type='PEDIDO_CREADO'")}
    assert left == {"vigente-sqlite", "vigente-iso-local", "vigente-iso-utc", "sin-fecha"}
    # la purga deja su propio evento de auditoría y no se borra a sí misma
    assert erp.execute(
        "SELECT COUNT(*) FROM wa_event_log WHERE event_type='WA_MESSAGE_RETENTION_PURGED'"
    ).fetchone()[0] == 1


def test_webhook_deliveries_drop_only_expired_and_the_tables_remain(store):
    erp = _erp_db()
    for i, days in enumerate((120, 91, 89, 0)):
        erp.execute("INSERT INTO whatsapp_webhook_deliveries "
                    "(id, provider, payload_sha256, provider_event_id, received_at) VALUES (?,?,?,?,?)",
                    (f"d-{i}", "meta", f"sha-{i}", None, _iso_utc(days)))
    erp.commit()

    result = _service(store, erp).purge(now=NOW)

    assert result["whatsapp_webhook_deliveries"] == 2
    assert sorted(r[0] for r in erp.execute("SELECT id FROM whatsapp_webhook_deliveries")) == ["d-2", "d-3"]
    tables = {r[0] for r in erp.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"wa_event_log", "whatsapp_webhook_deliveries", "ai_intent_log"} <= tables


def test_configured_log_days_are_respected_by_the_purge(store):
    erp = _erp_db()
    for i, days in enumerate((40, 20)):
        erp.execute("INSERT INTO whatsapp_webhook_deliveries "
                    "(id, provider, payload_sha256, received_at) VALUES (?,?,?,?)",
                    (f"d-{i}", "meta", f"sha-{i}", _iso_utc(days)))
        erp.execute("INSERT INTO wa_event_log (id, event_type, timestamp) VALUES (?,?,?)",
                    (f"e-{i}", "X", _sqlite_text(days)))
    erp.commit()

    result = _service(store, erp, log_days=30).purge(now=NOW)

    assert result["whatsapp_webhook_deliveries"] == 1 and result["wa_event_log"] == 1
    assert [r[0] for r in erp.execute("SELECT id FROM whatsapp_webhook_deliveries")] == ["d-1"]


def test_purge_runs_in_batches_is_idempotent_and_reports_counts(store):
    erp = _erp_db()
    for i in range(7):
        erp.execute("INSERT INTO wa_event_log (id, event_type, timestamp) VALUES (?,?,?)",
                    (f"e-{i}", "X", _sqlite_text(200)))
        erp.execute("INSERT INTO whatsapp_webhook_deliveries "
                    "(id, provider, payload_sha256, received_at) VALUES (?,?,?,?)",
                    (f"d-{i}", "mercadopago", f"sha-{i}", _iso_utc(200)))
    erp.commit()
    service = _service(store, erp, batch_size=2)

    first = service.purge(now=NOW)
    second = service.purge(now=NOW)

    assert first["wa_event_log"] == 7 and first["whatsapp_webhook_deliveries"] == 7
    assert second == {"message_log": 0, "ai_intent_log": 0,
                      "wa_event_log": 0, "whatsapp_webhook_deliveries": 0}
    eventos = [json.loads(r[0]) for r in erp.execute(
        "SELECT data_json FROM wa_event_log WHERE event_type='WA_MESSAGE_RETENTION_PURGED'"
        " ORDER BY rowid")]
    assert [e["wa_event_log"] for e in eventos] == [7, 0]
    assert [e["whatsapp_webhook_deliveries"] for e in eventos] == [7, 0]
    assert eventos[0]["log_days"] == 90 and eventos[0]["message_days"] == 90
    assert eventos[0]["media_days"] == 7
    assert eventos[0]["log_cutoff"] == _sqlite_text(90)
