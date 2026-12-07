"""Repositorio de intenciones de pago (SDLC-PAY-007, migración 460).

SQL parametrizado; importes como TEXT Decimal. `save` aplica concurrencia
optimista con `version`: si otra sesión guardó en medio, lanza
`PaymentIntentConcurrencyError` en vez de pisarla. Nunca confirma: la
transacción es de `PaymentsUnitOfWork` o de quien la compone.
"""
from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Any

from backend.domain.payments.entities import PaymentIntent
from backend.domain.payments.enums import (
    PaymentChannel,
    PaymentIntentStatus,
    PaymentMethod,
    PaymentPurpose,
)
from backend.domain.payments.exceptions import (
    PaymentDomainError,
    PaymentIntentConcurrencyError,
)

_COLUMNS = (
    "id", "operation_id", "idempotency_key", "aggregate_type", "aggregate_id", "branch_id",
    "channel", "method", "purpose", "amount", "currency", "status", "provider",
    "provider_preference_id", "provider_order_id", "provider_payment_id", "checkout_url",
    "status_detail", "expires_at", "created_by", "created_at", "updated_at", "version",
)
_SELECT = f"SELECT {', '.join(_COLUMNS)} FROM payment_intents"


class PaymentIntentAlreadyOpenError(PaymentDomainError):
    """La venta/pedido ya tiene una intención viva."""


class PaymentIntentRepository:
    def __init__(self, connection: Any) -> None:
        self._conn = connection

    # ── lectura ──────────────────────────────────────────────────────────
    def get(self, intent_id: str) -> PaymentIntent | None:
        return self._one(f"{_SELECT} WHERE id=?", (intent_id,))

    def get_by_operation_id(self, operation_id: str) -> PaymentIntent | None:
        return self._one(f"{_SELECT} WHERE operation_id=?", (operation_id,))

    def find_open_for(self, aggregate_type: str, aggregate_id: str) -> PaymentIntent | None:
        return self._one(
            f"{_SELECT} WHERE aggregate_type=? AND aggregate_id=?"
            " AND status IN ('CREATED','PENDING','UNKNOWN')", (aggregate_type, aggregate_id))

    def list_for(self, aggregate_type: str, aggregate_id: str) -> list[PaymentIntent]:
        rows = self._conn.execute(
            f"{_SELECT} WHERE aggregate_type=? AND aggregate_id=? ORDER BY id",
            (aggregate_type, aggregate_id)).fetchall()
        return [self._hydrate(r) for r in rows]

    def list_open(self, *, provider: str | None = None, updated_before: str | None = None,
                  limit: int = 50) -> list[PaymentIntent]:
        """Intenciones que todavía esperan al proveedor (SDLC-PAY-011), las más
        viejas primero. ``updated_before`` deja en paz las recién tocadas."""
        sql = f"{_SELECT} WHERE status IN ('CREATED','PENDING','UNKNOWN')"
        params: list = []
        if provider is not None:
            sql += " AND provider=?"
            params.append(provider)
        if updated_before is not None:
            sql += " AND updated_at <= ?"
            params.append(updated_before)
        sql += " ORDER BY updated_at, id LIMIT ?"
        params.append(max(1, int(limit)))
        return [self._hydrate(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def find_by_provider_reference(self, *, provider_order_id: str | None = None,
                                   provider_payment_id: str | None = None,
                                   external_reference: str | None = None
                                   ) -> PaymentIntent | None:
        if external_reference:
            found = self.get(external_reference)
            if found is not None:
                return found
        if provider_order_id:
            found = self._one(f"{_SELECT} WHERE provider_order_id=?", (provider_order_id,))
            if found is not None:
                return found
        if provider_payment_id:
            return self._one(f"{_SELECT} WHERE provider_payment_id=?", (provider_payment_id,))
        return None

    def is_provider_approved_payment(self, *, aggregate_type: str, aggregate_id: str,
                                     provider_payment_id: str) -> bool:
        """¿Ese id de pago lo aprobó el proveedor para esta venta/pedido?
        Sin la tabla (base sin la migración 460) no hay pagos aprobados."""
        try:
            row = self._conn.execute(
                "SELECT 1 FROM payment_intents WHERE aggregate_type=? AND aggregate_id=?"
                " AND provider_payment_id=? AND status IN ('APPROVED','REFUNDED')",
                (aggregate_type, aggregate_id, provider_payment_id)).fetchone()
        except sqlite3.OperationalError:
            return False
        return row is not None

    # ── escritura ────────────────────────────────────────────────────────
    def add(self, intent: PaymentIntent) -> None:
        params = self._params(intent)
        try:
            self._conn.execute(
                f"INSERT INTO payment_intents ({', '.join(_COLUMNS)})"
                f" VALUES ({', '.join('?' for _ in _COLUMNS)})", params)
        except sqlite3.IntegrityError as exc:
            if "aggregate_type" in str(exc):
                raise PaymentIntentAlreadyOpenError(
                    "La venta ya tiene un cobro electrónico en curso") from exc
            raise

    def save(self, intent: PaymentIntent) -> None:
        sets = ", ".join(f"{c}=?" for c in _COLUMNS if c not in ("id", "version"))
        values = [v for c, v in zip(_COLUMNS, self._params(intent)) if c not in ("id", "version")]
        cur = self._conn.execute(
            f"UPDATE payment_intents SET {sets}, version=version+1 WHERE id=? AND version=?",
            (*values, intent.id, intent.version))
        if cur.rowcount != 1:
            raise PaymentIntentConcurrencyError(
                "Otra sesión actualizó el cobro electrónico; vuelve a consultarlo")
        intent.version += 1

    # ── mapeo ────────────────────────────────────────────────────────────
    def _one(self, sql: str, params: tuple) -> PaymentIntent | None:
        row = self._conn.execute(sql, params).fetchone()
        return None if row is None else self._hydrate(row)

    @staticmethod
    def _params(intent: PaymentIntent) -> tuple:
        return (
            intent.id, intent.operation_id, intent.idempotency_key, intent.aggregate_type,
            intent.aggregate_id, intent.branch_id, intent.channel.value, intent.method.value,
            intent.purpose.value, str(intent.amount), intent.currency, intent.status.value,
            intent.provider, intent.provider_preference_id, intent.provider_order_id,
            intent.provider_payment_id, intent.checkout_url, intent.status_detail,
            intent.expires_at, intent.created_by, intent.created_at, intent.updated_at,
            intent.version,
        )

    @staticmethod
    def _hydrate(row) -> PaymentIntent:
        data = dict(zip(_COLUMNS, tuple(row)))
        return PaymentIntent(
            id=data["id"], aggregate_type=data["aggregate_type"],
            aggregate_id=data["aggregate_id"], channel=PaymentChannel(data["channel"]),
            method=PaymentMethod(data["method"]), purpose=PaymentPurpose(data["purpose"]),
            amount=Decimal(data["amount"]), currency=data["currency"],
            status=PaymentIntentStatus(data["status"]),
            idempotency_key=data["idempotency_key"],
            provider_preference_id=data["provider_preference_id"],
            provider_order_id=data["provider_order_id"], checkout_url=data["checkout_url"],
            provider_payment_id=data["provider_payment_id"], expires_at=data["expires_at"],
            created_at=data["created_at"], updated_at=data["updated_at"],
            operation_id=data["operation_id"], branch_id=data["branch_id"],
            created_by=data["created_by"], provider=data["provider"],
            status_detail=data["status_detail"], version=int(data["version"] or 0),
        )
