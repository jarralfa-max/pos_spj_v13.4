"""Ayudantes de prueba de SDLC-WA-016 (no es un archivo de pruebas).

- `fake_runtime(**partes)`: un `ChannelRuntime` con sólo las piezas que la
  prueba necesita (el resto en `None`), para montar routers sueltos en una
  `FastAPI()` de prueba vía `app.state.runtime`.
- `build_test_root(conn)`: el `WhatsAppCompositionRoot` real sobre una
  conexión de prueba, con todos sus servicios armados con sus dependencias.
- `wire(Servicio, raiz_falsa)`: arma un servicio pasándole, por nombre, las
  dependencias que declara su constructor, leídas de una raíz falsa de prueba.
"""
from __future__ import annotations

import dataclasses
import inspect

from whatsapp_service.bootstrap.channel_runtime import ChannelRuntime


def fake_runtime(**parts) -> ChannelRuntime:
    values = {field.name: None for field in dataclasses.fields(ChannelRuntime)}
    unknown = set(parts) - set(values)
    assert not unknown, f"ChannelRuntime no tiene {sorted(unknown)}"
    values.update(parts)
    return ChannelRuntime(**values)


def build_test_root(conn, **kwargs):
    from whatsapp_service.bootstrap.composition_root import WhatsAppCompositionRoot

    return WhatsAppCompositionRoot(conn, **kwargs)


def wire(service_cls, root, **overrides):
    """`Servicio(dep_a=root.dep_a, ...)` según la firma del constructor."""
    kwargs = {}
    for name, param in inspect.signature(service_cls.__init__).parameters.items():
        if name == "self" or param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        if name in overrides:
            kwargs[name] = overrides[name]
        elif hasattr(root, name):
            kwargs[name] = getattr(root, name)
        elif param.default is inspect.Parameter.empty:
            raise AttributeError(f"{type(root).__name__} no tiene {name!r} para {service_cls.__name__}")
    return service_cls(**kwargs)
