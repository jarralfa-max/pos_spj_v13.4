"""SDLC-ASSET-010 — formato configurable del folio operativo del activo (§13)."""

import pytest

from backend.domain.assets.exceptions import AssetDomainError
from backend.domain.assets.value_objects.asset_number_format import AssetNumberFormat


def test_default_is_act_six_digits_with_branch_code():
    fmt = AssetNumberFormat()
    assert (fmt.prefix, fmt.digits, fmt.include_branch_code) == ("ACT", 6, True)
    assert fmt.render("ACT-QRO", 234) == "ACT-QRO-000234"


@pytest.mark.parametrize("prefix", ["", "act", "1ACT", "ACT-X", "ABCDEFGHIJK"])
def test_invalid_prefix(prefix):
    with pytest.raises(AssetDomainError):
        AssetNumberFormat(prefix=prefix)


@pytest.mark.parametrize("digits", [3, 11, True, "6"])
def test_invalid_digits(digits):
    with pytest.raises(AssetDomainError):
        AssetNumberFormat(digits=digits)


def test_number_starts_at_one():
    with pytest.raises(AssetDomainError):
        AssetNumberFormat().render("ACT", 0)
