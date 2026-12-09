"""PricingRepository — persistence for lists / prices / costs (PRC-4).

Money ↔ (amount TEXT, currency TEXT); branch scope uses '' for "all branches"
(mapped to None on the entity). Never commits (the caller owns the transaction).
Parametrized queries only.
"""

from __future__ import annotations

from decimal import Decimal

from backend.domain.pricing.entities.price_list import PriceList
from backend.domain.pricing.entities.price_revision import (
    PriceRevision,
    governing_revision,
)
from backend.domain.pricing.entities.product_cost import ProductCost
from backend.domain.pricing.entities.product_price import ProductPrice, VolumePrice
from backend.domain.pricing.enums import CostMethod, PriceListKind, PriceListStatus
from backend.domain.pricing.exceptions import UnknownPriceListStatusError
from backend.domain.pricing.value_objects.money import Money
from backend.shared.ids import new_uuid


def _money(amount: str | None, currency: str | None) -> Money | None:
    if amount is None:
        return None
    return Money(Decimal(amount), currency or "MXN")


class PricingRepository:
    def __init__(self, connection) -> None:
        self._conn = connection

    # ── price list ────────────────────────────────────────────────────────
    def save_list(self, pl: PriceList) -> None:
        self._conn.execute(
            # `created_by_user_id` NO se actualiza en el ON CONFLICT: el creador
            # de una lista no cambia nunca, y dejar que un UPDATE lo reescriba
            # permitiría que el aprobador se pusiera a sí mismo como creador y
            # burlara la segregación de funciones.
            """INSERT INTO price_list (id, code, name, kind, status, channel,
                discount_pct, inherits_from_id, created_by_user_id,
                approved_by_user_id, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?, datetime('now'))
               ON CONFLICT(id) DO UPDATE SET status=excluded.status,
                 discount_pct=excluded.discount_pct,
                 approved_by_user_id=excluded.approved_by_user_id,
                 updated_at=datetime('now')""",
            (pl.id, pl.code, pl.name, pl.kind.value, pl.status.value, pl.channel,
             str(pl.discount_pct), pl.inherits_from_id, pl.created_by_user_id,
             pl.approved_by_user_id))

    def get_list(self, list_id: str) -> PriceList | None:
        row = self._conn.execute("SELECT * FROM price_list WHERE id=?", (list_id,)).fetchone()
        return self._row_to_list(row) if row else None

    def active_lists_of_kind(self, kind: PriceListKind) -> list[PriceList]:
        rows = self._conn.execute(
            "SELECT * FROM price_list WHERE kind=? AND status='ACTIVE' ORDER BY code",
            (kind.value,)).fetchall()
        return [self._row_to_list(row) for row in rows]

    def active_list_of_kind(self, kind: PriceListKind) -> PriceList | None:
        row = self._conn.execute(
            "SELECT * FROM price_list WHERE kind=? AND status='ACTIVE' "
            "ORDER BY updated_at DESC LIMIT 1", (kind.value,)).fetchone()
        return self._row_to_list(row) if row else None

    def price_counts(self, price_list_id: str, *, on_date: str) -> tuple[int, int]:
        """(precios guardados, precios que rigen hoy o rigen después).

        La segunda cifra excluye los VENCIDOS (`effective_to` anterior a
        `on_date`): una lista cuyos precios ya vencieron deja al POS sin precio
        exactamente igual que una vacía.
        """
        row = self._conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN effective_to IS NULL OR effective_to='' "
            "    OR substr(effective_to,1,10) >= ? THEN 1 ELSE 0 END) AS usable "
            "FROM product_price WHERE price_list_id=?",
            (on_date, price_list_id)).fetchone()
        return int(row["total"] or 0), int(row["usable"] or 0)

    @staticmethod
    def _row_to_list(row) -> PriceList:
        # Estado EXACTO o error concreto con el valor real guardado: ni se
        # adivina ni se convierte en silencio a otro estado.
        try:
            status = PriceListStatus(row["status"])
        except ValueError as exc:
            raise UnknownPriceListStatusError(
                row["status"], list_id=row["id"], code=row["code"]) from exc
        return PriceList(id=row["id"], code=row["code"], name=row["name"],
                         kind=PriceListKind(row["kind"]),
                         status=status, channel=row["channel"],
                         discount_pct=Decimal(row["discount_pct"]),
                         inherits_from_id=row["inherits_from_id"],
                         created_by_user_id=row["created_by_user_id"],
                         approved_by_user_id=row["approved_by_user_id"])

    # ── product price ─────────────────────────────────────────────────────
    def save_price(self, pp: ProductPrice) -> None:
        self._conn.execute(
            """INSERT INTO product_price (id, price_list_id, product_id, branch_id,
                sale_price, sale_price_currency, min_price, min_price_currency,
                effective_from, effective_to)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(price_list_id, product_id, branch_id) DO UPDATE SET
                 sale_price=excluded.sale_price,
                 sale_price_currency=excluded.sale_price_currency,
                 min_price=excluded.min_price, min_price_currency=excluded.min_price_currency,
                 effective_from=excluded.effective_from,
                 effective_to=excluded.effective_to""",
            # La vigencia SÍ se actualiza: antes el upsert la omitía, así que
            # editar un precio existente para programarlo (o quitarle la fecha)
            # respondía "Precio actualizado" y la fila seguía con la vigencia
            # anterior. La fila guarda exactamente el precio que se capturó.
            (pp.id, pp.price_list_id, pp.product_id, pp.branch_id or "",
             str(pp.sale_price.amount), pp.sale_price.currency,
             None if pp.min_price is None else str(pp.min_price.amount),
             None if pp.min_price is None else pp.min_price.currency,
             pp.effective_from, pp.effective_to))

    def get_price(self, *, price_list_id: str, product_id: str, branch_id: str | None
                  ) -> ProductPrice | None:
        """Branch-specific price first, then the all-branches ('') fallback."""
        row = None
        if branch_id:
            row = self._conn.execute(
                "SELECT * FROM product_price WHERE price_list_id=? AND product_id=? "
                "AND branch_id=?", (price_list_id, product_id, branch_id)).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT * FROM product_price WHERE price_list_id=? AND product_id=? "
                "AND branch_id=''", (price_list_id, product_id)).fetchone()
        return self._row_to_price(row) if row else None

    def get_price_row(self, *, price_list_id: str, product_id: str,
                      branch_id: str | None) -> ProductPrice | None:
        """La fila EXACTA de (lista, producto, sucursal), sin respaldo.

        Es la que necesita quien ESCRIBE. `get_price` cae al precio de todas las
        sucursales cuando la sucursal no tiene el suyo, y los casos de uso
        reutilizaban ese `id` para la fila nueva de la sucursal: el INSERT
        chocaba con la llave primaria de la fila general y fijar un precio por
        sucursal reventaba con `IntegrityError` cuando ya existía el general.
        """
        row = self._conn.execute(
            "SELECT * FROM product_price WHERE price_list_id=? AND product_id=? "
            "AND branch_id=?", (price_list_id, product_id, branch_id or "")).fetchone()
        return self._row_to_price(row) if row else None

    def get_price_by_id(self, product_price_id: str) -> ProductPrice | None:
        row = self._conn.execute(
            "SELECT * FROM product_price WHERE id=?", (product_price_id,)).fetchone()
        return self._row_to_price(row) if row else None

    def effective_price(self, *, price_list_id: str, product_id: str,
                        branch_id: str | None, on_date: str) -> ProductPrice | None:
        """El precio que RIGE en `on_date` (AAAA-MM-DD): el de la sucursal si
        rige, si no el de todas las sucursales si rige.

        `get_price` no mira fechas, y el motor lo usaba: un precio programado
        con "Programar vigencia" se cobraba desde el día en que se capturaba, y
        uno vencido se seguía cobrando (medido el 2026-09-18). `get_price` se
        conserva tal cual para quien edita precios: ésos buscan la FILA guardada
        (upsert por lista/producto/sucursal), no el precio vigente.

        SDLC-PRICE-001: si la línea tiene una REVISIÓN vigente ese día, rige la
        revisión (con el `id` de la línea, para que sus escalas por volumen
        sigan aplicando); si no, la fila con su propia vigencia.
        """
        dia = str(on_date)[:10]
        for sucursal in ((branch_id,) if branch_id else ()) + ("",):
            row = self._conn.execute(
                "SELECT * FROM product_price WHERE price_list_id=? AND product_id=? "
                "AND branch_id=?", (price_list_id, product_id, sucursal)).fetchone()
            if row is None:
                continue
            linea = self._row_to_price(row)
            revision = governing_revision(self.revisions_of_line(linea.id), dia)
            if revision is not None:
                return ProductPrice(
                    id=linea.id, price_list_id=linea.price_list_id,
                    product_id=linea.product_id, branch_id=linea.branch_id,
                    sale_price=revision.sale_price, min_price=revision.min_price,
                    effective_from=revision.effective_from,
                    effective_to=revision.effective_to)
            if self._row_is_current(row, dia):
                return linea
        return None

    @staticmethod
    def _row_is_current(row, dia: str) -> bool:
        desde = str(row["effective_from"] or "")[:10]
        hasta = str(row["effective_to"] or "")[:10]
        return (not desde or desde <= dia) and (not hasta or hasta >= dia)

    # ── revisiones de línea (SDLC-PRICE-001) ──────────────────────────────
    def _has_revisions_table(self) -> bool:
        """Bases hechas a mano (pruebas, herramientas) pueden no tenerla: sin
        tabla no hay revisiones, y el precio es el de la línea como antes."""
        if not hasattr(self, "_revisions_table"):
            self._revisions_table = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='product_price_revision'").fetchone() is not None
        return self._revisions_table

    def save_revision(self, rev: PriceRevision) -> None:
        self._conn.execute(
            """INSERT INTO product_price_revision (id, product_price_id, price_list_id,
                product_id, branch_id, sale_price, sale_price_currency, min_price,
                min_price_currency, effective_from, effective_to, reason,
                created_by_user_id, approved_by_user_id, operation_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rev.id, rev.product_price_id, rev.price_list_id, rev.product_id,
             rev.branch_id or "", str(rev.sale_price.amount), rev.sale_price.currency,
             None if rev.min_price is None else str(rev.min_price.amount),
             None if rev.min_price is None else rev.min_price.currency,
             rev.effective_from, rev.effective_to, rev.reason,
             rev.created_by_user_id, rev.approved_by_user_id, rev.operation_id))

    def revisions_of_line(self, product_price_id: str) -> list[PriceRevision]:
        if not self._has_revisions_table():
            return []
        rows = self._conn.execute(
            "SELECT * FROM product_price_revision WHERE product_price_id=? "
            "ORDER BY effective_from", (product_price_id,)).fetchall()
        return [PriceRevision(
            id=r["id"], product_price_id=r["product_price_id"],
            price_list_id=r["price_list_id"], product_id=r["product_id"],
            branch_id=r["branch_id"] or None,
            sale_price=_money(r["sale_price"], r["sale_price_currency"]),
            min_price=_money(r["min_price"], r["min_price_currency"]),
            effective_from=r["effective_from"], effective_to=r["effective_to"],
            reason=r["reason"], created_by_user_id=r["created_by_user_id"],
            approved_by_user_id=r["approved_by_user_id"],
            operation_id=r["operation_id"]) for r in rows]

    def active_channel_list(self, channel: str | None) -> PriceList | None:
        """La lista de CANAL activa de ESE canal, o ninguna.

        Antes el motor tomaba "la" lista de canal activa —cualquiera— y la
        aplicaba a TODAS las ventas: una lista de WhatsApp se cobraba también
        en el mostrador (medido: 120 en vez de 100). Sin canal pedido no se
        aplica ninguna lista de canal.
        """
        canal = str(channel or "").strip().upper()
        if not canal:
            return None
        row = self._conn.execute(
            "SELECT * FROM price_list WHERE kind='CHANNEL' AND status='ACTIVE' "
            "AND UPPER(TRIM(COALESCE(channel,'')))=? "
            "ORDER BY updated_at DESC LIMIT 1", (canal,)).fetchone()
        return self._row_to_list(row) if row else None

    def prices_of_list(self, price_list_id: str) -> list[ProductPrice]:
        """Todos los precios de una lista.

        Existe para DUPLICAR. Sin esta lectura, una copia sólo podría clonar la
        cabecera y dejaría una lista vacía haciéndose pasar por copia de otra —
        que es peor que no ofrecer la acción.
        """
        rows = self._conn.execute(
            "SELECT * FROM product_price WHERE price_list_id=? ORDER BY product_id",
            (price_list_id,)).fetchall()
        return [self._row_to_price(r) for r in rows]

    @staticmethod
    def _row_to_price(row) -> ProductPrice:
        return ProductPrice(
            id=row["id"], price_list_id=row["price_list_id"], product_id=row["product_id"],
            branch_id=row["branch_id"] or None,
            sale_price=_money(row["sale_price"], row["sale_price_currency"]),
            min_price=_money(row["min_price"], row["min_price_currency"]),
            effective_from=row["effective_from"], effective_to=row["effective_to"])

    # ── volume price ──────────────────────────────────────────────────────
    def save_volume(self, v: VolumePrice) -> None:
        self._conn.execute(
            "INSERT INTO volume_price (id, product_price_id, min_quantity, price, "
            "price_currency) VALUES (?,?,?,?,?)",
            (v.id, v.product_price_id, str(v.min_quantity), str(v.price.amount),
             v.price.currency))

    def volume_tiers(self, product_price_id: str) -> list[VolumePrice]:
        rows = self._conn.execute(
            "SELECT * FROM volume_price WHERE product_price_id=? ORDER BY min_quantity",
            (product_price_id,)).fetchall()
        return [VolumePrice(id=r["id"], product_price_id=r["product_price_id"],
                            min_quantity=Decimal(r["min_quantity"]),
                            price=_money(r["price"], r["price_currency"])) for r in rows]

    # ── customer list ─────────────────────────────────────────────────────
    def assign_customer_list(self, customer_id: str, price_list_id: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO customer_price_list (customer_id, price_list_id) "
            "VALUES (?,?)", (customer_id, price_list_id))

    def customer_list_id(self, customer_id: str) -> str | None:
        """La lista de cliente que rige: la ACTIVA asignada más recientemente.

        Antes era `LIMIT 1` sin `ORDER BY`: con dos listas asignadas, el precio
        cobrado dependía del orden físico de las filas (SDLC-PRICE-002). El
        desempate por id de lista sólo hace estable el caso de dos asignaciones
        en el mismo instante.
        """
        row = self._conn.execute(
            "SELECT cpl.price_list_id FROM customer_price_list cpl "
            "JOIN price_list pl ON pl.id = cpl.price_list_id "
            "WHERE cpl.customer_id=? AND pl.status='ACTIVE' "
            "ORDER BY cpl.assigned_at DESC, cpl.price_list_id DESC LIMIT 1",
            (customer_id,)).fetchone()
        return row["price_list_id"] if row else None

    # ── product cost ──────────────────────────────────────────────────────
    def save_cost(self, c: ProductCost) -> None:
        self._conn.execute(
            """INSERT INTO product_cost (id, product_id, branch_id, average_cost,
                average_cost_currency, last_cost, standard_cost, cost_method, effective_from)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(product_id, branch_id) DO UPDATE SET
                 average_cost=excluded.average_cost, last_cost=excluded.last_cost,
                 standard_cost=excluded.standard_cost, cost_method=excluded.cost_method,
                 updated_at=datetime('now')""",
            (c.id, c.product_id, c.branch_id or "", str(c.average_cost.amount),
             c.average_cost.currency,
             None if c.last_cost is None else str(c.last_cost.amount),
             None if c.standard_cost is None else str(c.standard_cost.amount),
             c.cost_method.value, c.effective_from))

    def cost_basis(self, product_id: str, branch_id: str = "") -> tuple[Money | None, Decimal]:
        """Prior (average_cost, tracked_quantity) used by the moving average."""
        row = self._conn.execute(
            "SELECT average_cost, average_cost_currency, tracked_quantity FROM product_cost "
            "WHERE product_id=? AND branch_id=?", (product_id, branch_id)).fetchone()
        if row is None:
            return None, Decimal("0")
        avg = _money(row["average_cost"], row["average_cost_currency"])
        qty = Decimal(row["tracked_quantity"]) if row["tracked_quantity"] else Decimal("0")
        return avg, qty

    def upsert_cost_basis(self, *, product_id: str, branch_id: str, average: Money,
                          last: Money, tracked_quantity: Decimal) -> None:
        self._conn.execute(
            """INSERT INTO product_cost (id, product_id, branch_id, average_cost,
                average_cost_currency, last_cost, cost_method, tracked_quantity)
               VALUES (?,?,?,?,?,?, 'AVERAGE', ?)
               ON CONFLICT(product_id, branch_id) DO UPDATE SET
                 average_cost=excluded.average_cost,
                 average_cost_currency=excluded.average_cost_currency,
                 last_cost=excluded.last_cost,
                 tracked_quantity=excluded.tracked_quantity,
                 updated_at=datetime('now')""",
            (new_uuid(), product_id, branch_id or "", str(average.amount), average.currency,
             str(last.amount), str(tracked_quantity)))

    def cost_change_applied(self, product_id: str, operation_id: str) -> bool:
        """Idempotency: a cost change already logged for this (product, event)."""
        return self._conn.execute(
            "SELECT 1 FROM price_change_log WHERE product_id=? AND field='cost' "
            "AND operation_id=? LIMIT 1", (product_id, operation_id)).fetchone() is not None

    def log_cost_change(self, *, product_id: str, branch_id: str | None, old_value: Money | None,
                        new_value: Money, operation_id: str, user_id: str | None = None) -> None:
        self._conn.execute(
            """INSERT INTO price_change_log (id, product_id, branch_id, field, old_value,
                new_value, currency, user_id, operation_id)
               VALUES (?,?,?, 'cost', ?,?,?,?,?)""",
            (new_uuid(), product_id, branch_id or None,
             None if old_value is None else str(old_value.amount),
             str(new_value.amount), new_value.currency, user_id, operation_id))

    def log_price_change(self, *, product_id: str, branch_id: str | None, field: str,
                         old_value: Money | None, new_value: Money, operation_id: str,
                         user_id: str | None = None, authorized_by: str | None = None,
                         reason: str | None = None) -> None:
        """Auditoría de un cambio de PRECIO (`sale_price` | `min_price`).

        `log_cost_change` fija `field='cost'`, así que no servía para esto: la
        tabla `price_change_log` está diseñada para los tres campos —su propio
        comentario en el DDL dice `sale_price | min_price | cost`— pero no había
        manera de registrar los dos primeros. Un cambio de precio quedaba sin
        rastro, que es justo lo que esa tabla existe para impedir.

        `authorized_by` queda poblado cuando el cambio pasó por una
        autorización en caliente (vender bajo el mínimo).
        """
        self._conn.execute(
            """INSERT INTO price_change_log (id, product_id, branch_id, field,
                old_value, new_value, currency, user_id, authorized_by,
                operation_id, reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (new_uuid(), product_id, branch_id or None, field,
             None if old_value is None else str(old_value.amount),
             str(new_value.amount), new_value.currency, user_id, authorized_by,
             operation_id, reason))

    def enqueue_event(self, *, event_id: str, event_name: str, operation_id: str | None,
                      entity_id: str | None, payload: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO pricing_outbox (id, event_id, event_name, operation_id, "
            "entity_id, payload) VALUES (?,?,?,?,?,?)",
            (new_uuid(), event_id, event_name, operation_id, entity_id, payload))

    def get_cost(self, product_id: str, branch_id: str | None = None) -> ProductCost | None:
        row = None
        if branch_id:
            row = self._conn.execute(
                "SELECT * FROM product_cost WHERE product_id=? AND branch_id=?",
                (product_id, branch_id)).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT * FROM product_cost WHERE product_id=? AND branch_id=''",
                (product_id,)).fetchone()
        if row is None:
            return None
        return ProductCost(
            id=row["id"], product_id=row["product_id"], branch_id=row["branch_id"] or None,
            average_cost=_money(row["average_cost"], row["average_cost_currency"]),
            last_cost=_money(row["last_cost"], row["average_cost_currency"]),
            standard_cost=_money(row["standard_cost"], row["average_cost_currency"]),
            cost_method=CostMethod(row["cost_method"]), effective_from=row["effective_from"])
