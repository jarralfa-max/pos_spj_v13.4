"""Teléfonos del canal. SDLC-WA-012: la normalización E.164 es la única del
ERP (`backend.shared.phone`); aquí sólo se reexporta. `possible_match_key`
(últimos 10 dígitos) sirve para acotar candidatos en SQL, nunca para decidir
quién es el cliente: eso se hace comparando el E.164 completo."""
from __future__ import annotations

from backend.shared.phone import digits_only, same_phone, to_e164


def normalize_to_digits(phone: str) -> str:
    return digits_only(phone)


def normalize_to_mx_local10(phone: str) -> str:
    digits = normalize_to_digits(phone)
    if not digits:
        return ""
    if digits.startswith("521") and len(digits) >= 13:
        return digits[-10:]
    if digits.startswith("52") and len(digits) >= 12:
        return digits[-10:]
    return digits[-10:] if len(digits) >= 10 else digits


def normalize_to_e164(phone: str, default_country: str = "MX") -> str:
    return to_e164(phone, default_country)


def same_customer_phone(a: str, b: str) -> bool:
    return same_phone(a, b)


def possible_match_key(phone: str) -> str:
    return normalize_to_mx_local10(phone) or normalize_to_digits(phone)
