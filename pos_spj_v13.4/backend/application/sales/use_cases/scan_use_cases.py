"""ScanCodeRouter — POS-12/§17's normalized scan-dispatch point.

Three real, parallel scanner mechanisms coexist in `modulos/ventas.py`
today (`LectorQR`/`LectorQRSerial`, `_ScanContextFilter`, the separate
`_scanner_timer` buffering/timing mechanism configured from
`hardware_config`), none sharing a dispatch vocabulary — confirmed by
research, not assumed. Converging their widget-level input handling is out
of scope here (this pipeline does not touch `modulos/ventas.py` beyond
narrow, justified fixes); what genuinely belongs in the application layer,
and was previously duplicated ad hoc wherever a raw scanned string needed
to become an action, is: "given a code and a context, do the one right
Sales thing" — resolve a product and add it to the cart, or resolve a
customer card and assign it. This is that single decision point, reusing
`AddSaleLineUseCase` (SALES-8) and `ScanLoyaltyCardForSaleUseCase` (SALES-10)
rather than duplicating either's logic.
"""

from __future__ import annotations

from decimal import Decimal

from backend.application.commercial_instruments.queries.piece_resolver import looks_like_piece
from backend.application.sales.authorization import SalesAuthorizationPolicy
from backend.application.sales.queries.catalog_query_service import SalesCatalogQueryService
from backend.application.sales.result import SaleResult, fail_from_domain_error
from backend.application.sales.use_cases.cart_use_cases import AddSaleLineUseCase
from backend.application.sales.use_cases.customer_use_cases import ScanLoyaltyCardForSaleUseCase
from backend.domain.sales.enums import ScanContext
from backend.domain.sales.exceptions import ProductNotSellableError, ScanCodeNotResolvedError


class ScanCodeRouter:
    """`pricing` (auditoría V04, 2026-10-15): el escáner agrega la línea por el
    MISMO caso de uso que el clic, que resuelve el precio en Precios (sucursal,
    cliente, volumen). Antes el escáner cobraba el precio de la lista base del
    catálogo y el clic el de Precios: mismo artículo, dos precios."""

    def __init__(self, sales_authorization: SalesAuthorizationPolicy | None = None,
                 *, pricing=None) -> None:
        self._sales_auth = sales_authorization
        self._pricing = pricing

    def route(
        self, connection, *, sale_id: str, code: str, context: ScanContext,
        branch_id: str, actor_user_id: str, operation_id: str,
    ) -> SaleResult:
        code = (code or "").strip()
        if not code:
            return fail_from_domain_error(
                ScanCodeNotResolvedError("Código escaneado vacío"), operation_id=operation_id)
        # Pieza de un lote de cupones o vales (auditoría de Fidelidad 968e0bc): el
        # cajero escanea igual que un producto y la pantalla la lleva a su lugar —
        # el cupón al carrito, el vale al cobro—. No compite con un SKU: la forma
        # `CUP`/`VAL` + 16 caracteres Base32 es exclusiva de las piezas.
        tipo = looks_like_piece(code)
        if tipo is not None:
            return SaleResult.fail(
                "Cupón escaneado" if tipo == "COUPON" else "Vale escaneado",
                "INSTRUMENT_SCANNED", operation_id=operation_id, instrument_kind=tipo,
                code=code)

        if context in (ScanContext.PRODUCT, ScanContext.AUTO):
            product = SalesCatalogQueryService(connection).find_by_code(branch_id=branch_id, code=code)
            if product is not None:
                if not product.sellable:
                    return fail_from_domain_error(
                        ProductNotSellableError(
                            f"{product.name}: " + ("; ".join(product.warnings)
                                                   or "no se puede vender")),
                        operation_id=operation_id)
                if product.sold_by_weight:
                    # Un producto por peso no se agrega como "1": quien escanea
                    # captura el peso y agrega la línea con él (§19). No es un
                    # error, es el siguiente paso; por eso viaja el producto.
                    return SaleResult.fail(
                        f"{product.name} se vende por peso: captura el peso.",
                        "WEIGHT_REQUIRED", operation_id=operation_id, product=product)
                added = AddSaleLineUseCase(self._sales_auth, pricing=self._pricing).execute(
                    connection, sale_id=sale_id, product_id=product.product_id,
                    quantity=Decimal("1"), unit_price=product.effective_price,
                    actor_user_id=actor_user_id, operation_id=operation_id,
                    quantity_unit=product.unit or "PZA",
                    product_snapshot={"name": product.name, "sku": product.sku,
                                      "unit": product.unit,
                                      "by_weight": bool(product.sold_by_weight)})
                if added.error_code in ("PRICING_ENGINE_FAILED", "BELOW_MINIMUM"):
                    # SDLC-SALES-001: la pantalla pide la autorización con el producto.
                    return SaleResult.fail(added.message, added.error_code,
                                           operation_id=operation_id, product=product)
                return added
            if context is ScanContext.PRODUCT:
                return fail_from_domain_error(
                    ScanCodeNotResolvedError(f"Ningún producto coincide con {code!r}"),
                    operation_id=operation_id)

        return ScanLoyaltyCardForSaleUseCase(self._sales_auth).execute(
            connection, sale_id=sale_id, card_code=code, actor_user_id=actor_user_id,
            operation_id=operation_id)
