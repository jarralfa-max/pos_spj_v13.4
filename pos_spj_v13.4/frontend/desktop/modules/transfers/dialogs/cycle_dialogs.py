"""Diálogos del ciclo de una transferencia (integración Logística 32cfbf):
rechazar, despachar con verificador independiente y recibir por renglón.
Validan antes de cerrar; las reglas (segregación, saldos) las aplica el caso de uso."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from PyQt5.QtWidgets import QComboBox, QLabel

from frontend.desktop.components import (
    DecimalInput,
    FormDialog,
    PasswordInput,
    StandardCheckBox,
    StandardLineEdit,
)
from backend.shared.ids import new_uuid


class _Dialog(FormDialog):
    def __init__(self, parent=None, *, title: str, ok_text: str, width: int = 560) -> None:
        super().__init__(parent, title=title, width=width)
        self._error = QLabel("", self)
        self._error.setObjectName("textDanger")
        self._error.setWordWrap(True)
        self._ok_text = ok_text

    def _finish(self) -> None:
        self.form.addRow(self._error)
        self.add_button_box(ok_text=self._ok_text, on_accept=self._accept_if_valid)

    def problem(self) -> str | None:
        return None

    def _accept_if_valid(self) -> None:
        problema = self.problem()
        self._error.setText(problema or "")
        if problema is None:
            self.accept()


class RejectTransferDialog(_Dialog):
    def __init__(self, parent=None, *, number: str) -> None:
        super().__init__(parent, title=f"Rechazar {number}", ok_text="Rechazar")
        self.reason = StandardLineEdit(self, placeholder="Motivo (obligatorio)")
        self.form.addRow("Motivo:", self.reason)
        self._finish()

    def problem(self) -> str | None:
        return None if self.reason.text().strip() else "Captura el motivo del rechazo."


class DispatchTransferDialog(_Dialog):
    """El embarque exige que OTRA persona verifique la carga (usuario y clave)."""

    def __init__(self, parent=None, *, detail: dict, verify) -> None:
        super().__init__(parent, title=f"Despachar {detail['number']}", ok_text="Despachar")
        self._verify = verify
        self.verifier_user_id: str | None = None
        resumen = ", ".join(f"{l['product_name']} {l['picked']}" for l in detail["lines"]
                            if Decimal(str(l["picked"])) > 0)
        self.form.addRow(QLabel(f"Se despacha lo surtido: {resumen}", self))
        self.user = StandardLineEdit(self, placeholder="Usuario de quien verifica la carga")
        self.password = PasswordInput(self, placeholder="Clave de quien verifica")
        self.seal = StandardLineEdit(self, placeholder="Sello (opcional)")
        self.vehicle = StandardLineEdit(self, placeholder="Vehículo (opcional)")
        self.temperature = DecimalInput(self, precision=1, nullable=True, suffix="°C")
        self._cold = bool(detail.get("cold_chain"))
        # SDLC-TRF-001 (decisión 2026-11-20): el origen pesa lo de peso variable.
        self._pesos: dict[str, tuple[str, DecimalInput]] = {}
        for l in detail["lines"]:
            if l.get("catch_weight") and Decimal(str(l["picked"])) > 0:
                peso = DecimalInput(self, precision=3, minimum="0", nullable=True,
                                    suffix=" kg")
                self._pesos[l["line_id"]] = (l["product_name"], peso)
                self.form.addRow(f"Peso de {l['product_name']}:", peso)
        self.form.addRow("Verifica:", self.user)
        self.form.addRow("Clave:", self.password)
        self.form.addRow("Sello:", self.seal)
        self.form.addRow("Vehículo:", self.vehicle)
        if self._cold:
            self.form.addRow("Temperatura:", self.temperature)
        self._finish()

    def weights(self) -> dict:
        return {lid: c.decimal_value() for lid, (_n, c) in self._pesos.items()
                if c.decimal_value() is not None}

    def problem(self) -> str | None:
        for nombre, campo in self._pesos.values():
            if not (campo.decimal_value() or 0) > 0:
                return f"{nombre}: pesa la mercancía antes de despacharla."
        if self._cold and self.temperature.decimal_value() is None:
            return "Cadena de frío: captura la temperatura al despachar."
        user_id, problema = self._verify(self.user.text().strip(), self.password.value())
        if user_id is None:
            return problema or "Usuario o clave del verificador incorrectos."
        self.verifier_user_id = user_id
        return None


class ReceiveTransferDialog(_Dialog):
    """Por renglón pendiente: cuánto llegó y si se acepta. Lo que no llegó queda
    como diferencia; lo rechazado entra en cuarentena.

    SDLC-TRF-001: según el perfil del producto pide además peso neto y piezas
    (peso variable), lote (de los que salieron del origen), caducidad y
    temperatura. ``operation_id`` se fija al abrir: reintentar la misma
    recepción no duplica la entrada."""

    def __init__(self, parent=None, *, detail: dict, shipment: dict) -> None:
        super().__init__(parent, title=f"Recibir {detail['number']} · {shipment['number']}",
                         ok_text="Confirmar recepción", width=640)
        self.operation_id = new_uuid()
        self._cold = bool(detail.get("cold_chain"))
        self._campos: dict[str, dict] = {}
        # SDLC-TRF-003: el almacén destino se confirma (o elige) al recibir.
        self.warehouse = QComboBox(self)
        for almacen_id, nombre in detail.get("destination_warehouses") or ():
            self.warehouse.addItem(nombre, almacen_id)
        omision = detail.get("default_destination_warehouse_id")
        if omision is not None and self.warehouse.findData(omision) >= 0:
            self.warehouse.setCurrentIndex(self.warehouse.findData(omision))
        self.warehouse.setEnabled(not detail.get("destination_warehouse_fixed"))
        if self.warehouse.count():
            self.form.addRow("Almacén destino:", self.warehouse)
        for linea in shipment["pending_lines"]:
            cantidad = DecimalInput(self, precision=3, minimum="0", nullable=True)
            cantidad.setPlaceholderText(f"Pendiente {linea['pending']}")
            aceptado = StandardCheckBox("Aceptar", self)
            aceptado.setChecked(True)
            campos = {"linea": linea, "cantidad": cantidad, "aceptado": aceptado,
                      "pendiente": Decimal(str(linea["pending"]))}
            self.form.addRow(f"{linea['product_name']} (pendiente {linea['pending']}):", cantidad)
            if linea.get("catch_weight"):
                campos["peso"] = DecimalInput(self, precision=3, minimum="0", nullable=True,
                                              suffix=" kg")
                campos["piezas"] = DecimalInput(self, precision=0, minimum="0", nullable=True)
                self.form.addRow("  Peso neto observado:", campos["peso"])
                self.form.addRow("  Piezas:", campos["piezas"])
            lotes = linea.get("lots") or []
            if linea.get("lot_required") or linea.get("expiration_required") or lotes:
                combo = QComboBox(self)
                for lote in lotes:
                    combo.addItem(lote["lot_code"] or lote["lot_id"], lote)
                campos["lote"] = combo
                self.form.addRow("  Lote:", combo)
            if linea.get("expiration_required"):
                campos["caducidad"] = StandardLineEdit(self, placeholder="AAAA-MM-DD")
                if lotes and lotes[0].get("expires_on"):
                    campos["caducidad"].setText(lotes[0]["expires_on"])
                self.form.addRow("  Caducidad:", campos["caducidad"])
            if linea.get("temperature_required") or self._cold:
                campos["temperatura"] = DecimalInput(self, precision=1, nullable=True,
                                                     suffix="°C")
                self.form.addRow("  Temperatura:", campos["temperatura"])
            self.form.addRow("", aceptado)
            self._campos[linea["line_id"]] = campos
        self._finish()

    def lines(self) -> list[dict]:
        resultado = []
        for lid, c in self._campos.items():
            if c["cantidad"].decimal_value() is None:
                continue
            fila = {"line_id": lid, "quantity": c["cantidad"].decimal_value(),
                    "accepted": c["aceptado"].isChecked()}
            if "peso" in c:
                fila["weight"] = c["peso"].decimal_value() or Decimal("0")
                fila["pieces"] = c["piezas"].decimal_value() or Decimal("0")
            if "lote" in c and c["lote"].currentData():
                fila["lot_id"] = c["lote"].currentData()["lot_id"]
            if "caducidad" in c and c["caducidad"].text().strip():
                fila["expires_on"] = c["caducidad"].text().strip()
            if "temperatura" in c:
                fila["temperature"] = c["temperatura"].decimal_value()
            resultado.append(fila)
        return resultado

    def warehouse_id(self) -> str | None:
        return self.warehouse.currentData() if self.warehouse.isEnabled() else None

    def problem(self) -> str | None:
        if self.warehouse.count() and self.warehouse.isEnabled() and not self.warehouse_id():
            return "Elige el almacén donde entra la mercancía."
        if not self.lines():
            return "Captura cuánto llegó de al menos un producto (0 si no llegó nada)."
        for c in self._campos.values():
            valor = c["cantidad"].decimal_value()
            if valor is None:
                continue
            nombre = c["linea"]["product_name"]
            if valor > c["pendiente"]:
                return f"No se puede recibir más de lo pendiente ({c['pendiente']})."
            if valor <= 0:
                continue
            if "peso" in c and not ((c["peso"].decimal_value() or 0) > 0
                                    and (c["piezas"].decimal_value() or 0) > 0):
                return f"{nombre}: captura el peso neto y las piezas que llegaron."
            if c["linea"].get("lot_required") and not (
                    "lote" in c and c["lote"].currentData()):
                return f"{nombre}: el producto exige lote y no salió ninguno con lote."
            if "caducidad" in c and c["caducidad"].text().strip():
                try:
                    date.fromisoformat(c["caducidad"].text().strip())
                except ValueError:
                    return f"{nombre}: la caducidad debe ser AAAA-MM-DD."
            if "temperatura" in c and c["temperatura"].decimal_value() is None:
                return f"{nombre}: captura la temperatura de llegada."
        return None
