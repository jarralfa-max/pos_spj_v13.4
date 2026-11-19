"""SDLC-INV-001 — «sólo Mermas puede dar de baja» (decisión del responsable,
2026-11-19). Inventario → Cuarentena ya no ofrece ni acepta disponer: no hay
botón, ni acción en el presenter, ni caso de uso cableado en su composición.
Mermas conserva su vía (``LossDispositionService`` → ``LossesInventoryGateway``
→ ``DisposeQuarantineUseCase``), que valúa y asienta.
"""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_la_pagina_de_cuarentena_no_ofrece_disponer():
    fuente = (ROOT / "frontend/desktop/modules/inventory/pages/quarantine_page.py").read_text(
        encoding="utf-8")
    assert "dispose_button" not in fuente and "_on_dispose" not in fuente
    assert "DisposeQuarantineDialog" not in fuente


def test_el_presenter_de_inventario_no_acepta_disponer():
    from frontend.desktop.modules.inventory.presenter import InventoryPresenter

    assert not hasattr(InventoryPresenter, "dispose_quarantine")
    assert "dispose_quarantine_uc" not in inspect.signature(InventoryPresenter).parameters
    with pytest.raises(TypeError):
        InventoryPresenter(connection_provider=lambda: None, dispose_quarantine_uc=object())


def test_la_composicion_de_inventario_no_cablea_la_disposicion():
    fuente = (ROOT / "frontend/desktop/modules/inventory/composition.py").read_text(
        encoding="utf-8")
    assert "dispose_quarantine" not in fuente and "DisposeQuarantineUseCase" not in fuente


def test_mermas_sigue_pudiendo_disponer():
    from backend.application.inventory.use_cases import DisposeQuarantineUseCase
    from backend.infrastructure.integrations.losses_inventory_gateway import (
        LossesInventoryGateway,
    )

    assert callable(LossesInventoryGateway.dispose_quarantine)
    assert DisposeQuarantineUseCase is not None
    factory = (ROOT / "backend/infrastructure/desktop/losses_factory.py").read_text(
        encoding="utf-8")
    assert "inventory_factory.dispose_quarantine()" in factory
    servicio = (ROOT / "backend/application/losses/disposition.py").read_text(encoding="utf-8")
    assert "self._inventory.dispose_quarantine(" in servicio
