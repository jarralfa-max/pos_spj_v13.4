"""Base migrada para las pruebas de BI (SDLC-BI-002).

Antes estas pruebas usaban una conexión SIN esquema y daban por bueno que cada
consulta tragara su error y devolviera cero. Ese era el defecto: un KPI roto se
veía como $0. Ahora una consulta rota es un error, así que las pruebas que
quieren "base vacía" usan una base migrada sin datos. Se migra una sola vez por
sesión y cada prueba recibe una copia en memoria.
"""
from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture(scope="session")
def _migrated_template():
    from migrations import engine

    template = sqlite3.connect(":memory:")
    engine.up(template)
    template.commit()
    yield template
    template.close()


@pytest.fixture
def migrated_conn(_migrated_template):
    connection = sqlite3.connect(":memory:")
    _migrated_template.backup(connection)
    yield connection
    connection.close()
