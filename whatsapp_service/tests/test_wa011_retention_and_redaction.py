"""SDLC-WA-011 — retención de mensajes, redacción al guardar y teléfonos fuera de los logs.

Antes `message_log` guardaba 500 caracteres del mensaje en claro sin caducidad,
`ai_intent_log` guardaba 160 caracteres del mensaje y un sha256 SIN sal de 16
hex del teléfono (se revierte enumerando números), sus errores se tragaban, no
había purga y varios logs imprimían el teléfono completo.

Decisión del responsable (2026-11-02): mensajes y media se conservan 7 días,
configurable; ninguna conversación tiene obligación de conservarse.
"""
from __future__ import annotations

import ast
import asyncio
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

SERVICE = Path(__file__).resolve().parents[1]


def _conversation_store(tmp_path):
    from whatsapp_service.state.conversation import ConversationStore

    return ConversationStore(str(tmp_path / "ctx.sqlite"))


def _channel_db():
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(":memory:")
    migrate_channel_schema(conn)
    return conn


# ── Redacción al guardar ─────────────────────────────────────────────────────

def test_message_log_masks_phones_emails_and_card_numbers(tmp_path):
    store = _conversation_store(tmp_path)
    try:
        store.log_message("wamid.1", "+5215512345678", "in",
                          "mi cel es 55 1234 5678, correo ana@example.com, tarjeta 4152313412345678")
        content = store.db.execute("SELECT content FROM message_log").fetchone()[0]
    finally:
        store.db.close()

    assert "5512345678" not in content.replace(" ", "")
    assert "ana@example.com" not in content
    assert "4152313412345678" not in content
    assert "***5678" in content and "mi cel es" in content


def test_ai_intent_log_keeps_no_text_and_no_reversible_phone_hash():
    from whatsapp_service.ai.audit_log import AIIntentAuditLog

    db = _channel_db()
    AIIntentAuditLog(db).write(phone="+5215512345678", message="quiero 2 kg de pechuga, mi tel 5512345678",
                               intent="pedido", confidence=Decimal("0.9"), source="ai")

    phone_hash, preview, intent = db.execute(
        "SELECT phone_hash, message_preview, intent FROM ai_intent_log").fetchone()
    assert intent == "pedido"
    assert preview is None
    assert phone_hash is None


def test_ai_intent_log_failure_is_logged_not_swallowed(caplog):
    from whatsapp_service.ai.audit_log import AIIntentAuditLog

    db = sqlite3.connect(":memory:")  # sin la tabla
    with caplog.at_level("WARNING", logger="wa.ai.audit"):
        AIIntentAuditLog(db).write(phone="+5215512345678", message="hola", intent="saludo",
                                   confidence=Decimal("1"), source="regex")
    assert any("ai_intent_log" in r.getMessage() for r in caplog.records)
    assert all("5512345678" not in r.getMessage() for r in caplog.records)


# ── Política de retención y purga ────────────────────────────────────────────

def test_retention_days_default_to_seven_and_are_configurable(monkeypatch):
    from whatsapp_service.config import settings

    monkeypatch.delenv("WA_MESSAGE_RETENTION_DAYS", raising=False)
    monkeypatch.delenv("WA_MEDIA_RETENTION_DAYS", raising=False)
    assert settings.get_message_retention_policy().message_days == 7
    assert settings.get_message_retention_policy().media_days == 7
    monkeypatch.setenv("WA_MESSAGE_RETENTION_DAYS", "30")
    monkeypatch.setenv("WA_MEDIA_RETENTION_DAYS", "3")
    assert settings.get_message_retention_policy().message_days == 30
    assert settings.get_message_retention_policy().media_days == 3
    monkeypatch.setenv("WA_MESSAGE_RETENTION_DAYS", "cero")
    assert settings.get_message_retention_policy().message_days == 7


def test_the_policy_rejects_non_positive_days():
    from whatsapp_service.domain.whatsapp.value_objects.message_retention_policy import (
        MessageRetentionPolicy,
    )

    with pytest.raises(ValueError):
        MessageRetentionPolicy(message_days=0, media_days=7)


def test_purge_deletes_only_what_is_older_than_the_policy_and_audits_it(tmp_path):
    from whatsapp_service.application.message_retention_service import MessageRetentionService
    from whatsapp_service.domain.whatsapp.value_objects.message_retention_policy import (
        MessageRetentionPolicy,
    )
    from whatsapp_service.erp.events import WAEventEmitter

    store = _conversation_store(tmp_path)
    erp = _channel_db()
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    viejo = (now - timedelta(days=8)).strftime("%Y-%m-%d %H:%M:%S")
    reciente = (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    for i, ts in enumerate((viejo, viejo, reciente)):
        store.db.execute("INSERT INTO message_log (id, message_id, phone, direction, content, timestamp)"
                         " VALUES (?,?,?,?,?,?)", (f"id-{i}", f"m-{i}", "+52", "in", "x", ts))
    for i, ts in enumerate((viejo, reciente)):
        erp.execute("INSERT INTO ai_intent_log (id, intent, created_at) VALUES (?,?,?)",
                    (f"ai-{i}", "pedido", ts))
    store.db.commit()
    erp.commit()

    service = MessageRetentionService(
        conversation_db=store.db, erp_db=erp, events=WAEventEmitter(erp),
        policy=MessageRetentionPolicy(message_days=7, media_days=7))
    result = service.purge(now=now)

    assert result == {"message_log": 2, "ai_intent_log": 1}
    assert [r[0] for r in store.db.execute("SELECT message_id FROM message_log")] == ["m-2"]
    assert erp.execute("SELECT id FROM ai_intent_log").fetchall() == [("ai-1",)]
    import json

    evento = erp.execute(
        "SELECT data_json FROM wa_event_log WHERE event_type='WA_MESSAGE_RETENTION_PURGED'").fetchone()
    datos = json.loads(evento[0])
    assert datos["message_log"] == 2 and datos["ai_intent_log"] == 1
    assert datos["message_days"] == 7
    store.db.close()


def test_channel_workers_run_the_purge_once_per_interval():
    from whatsapp_service.bootstrap.channel_workers import ChannelWorkers

    calls = []

    class _Dispatcher:
        async def run_once(self, limit):
            return 0

    class _Retention:
        def purge(self, now=None):
            calls.append(now)
            return {}

    workers = ChannelWorkers(dispatcher=_Dispatcher(), retention=_Retention(),
                             retention_interval_seconds=3600)
    asyncio.run(workers.run_cycle())
    asyncio.run(workers.run_cycle())
    assert len(calls) == 1


def test_the_runtime_wires_the_retention_service():
    import inspect

    from whatsapp_service.bootstrap import channel_runtime

    assert "MessageRetentionService" in inspect.getsource(channel_runtime.build_channel_runtime)


# ── Ningún log del canal imprime el teléfono completo ────────────────────────

_PHONE = re.compile(r"(phone|from_number|telefono|\bto\b|numero|cliente_tel|wa_id|destination)", re.I)
_SAFE = ("redact", "mask", "len(", "phone_number_id")


def _logged_phone_args():
    offenders = []
    for path in SERVICE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in ("logger", "log", "logging")
                    and node.func.attr in ("debug", "info", "warning", "error", "exception",
                                           "critical")):
                continue
            exprs = [a for a in node.args[1:]]
            if node.args and isinstance(node.args[0], ast.JoinedStr):
                exprs += [v.value for v in node.args[0].values if isinstance(v, ast.FormattedValue)]
            for expr in exprs:
                text = ast.unparse(expr)
                if _PHONE.search(text) and not any(s in text for s in _SAFE):
                    offenders.append(f"{path.relative_to(SERVICE)}:{node.lineno}: {text}")
    return offenders


def test_no_channel_log_prints_a_full_phone():
    assert _logged_phone_args() == []
