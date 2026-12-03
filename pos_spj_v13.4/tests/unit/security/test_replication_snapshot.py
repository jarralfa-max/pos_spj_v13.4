"""Fotos de seguridad y la regla «lo más restrictivo» (SDLC-SYNC-006, criterios 3 y 7).

Pruebas puras, sin base.
"""

from __future__ import annotations

import pytest

from backend.domain.security.replication_snapshot import (
    FORBIDDEN_FIELDS,
    RoleAssignmentSnapshot,
    RoleSnapshot,
    SnapshotError,
    UserSecuritySnapshot,
    assert_no_forbidden,
    merge_restrictive,
    snapshot_from_dict,
)

U = "01900000-0000-7000-8000-0000000000b1"
R = "01900000-0000-7000-8000-0000000000a3"
S1, S2, S3 = "s1", "s2", "s3"


def _user(**cambios) -> UserSecuritySnapshot:
    base = dict(user_id=U, username="ana", name="Ana", role_id=R, home_branch_id=S1,
                assigned_branch_ids=frozenset({S2, S3}), active=True,
                user_overrides=(("CLIENTES.buscar", True), ("POS.ver", False)),
                branch_overrides=((S2, "CLIENTES.activar", True),))
    base.update(cambios)
    return UserSecuritySnapshot(**base)


def _role(codes, *, active=True, name="cajero") -> RoleSnapshot:
    return RoleSnapshot(role_id=R, name=name, active=active, granted_codes=frozenset(codes))


def _assignment(**cambios) -> RoleAssignmentSnapshot:
    base = dict(assignment_id="a1", user_id=U, role_id=R, scope_type="COMPANY", scope_id="c1",
                valid_from="2026-01-01", valid_until="2026-12-31", status="ACTIVE",
                reason="cubre")
    base.update(cambios)
    return RoleAssignmentSnapshot(**base)


# ── ida y vuelta ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("foto", [_user(), _role({"POS.ver"}), _assignment()])
def test_snapshot_round_trips(foto):
    assert snapshot_from_dict(foto.kind, foto.to_dict()) == foto


# ── campos prohibidos (criterio 3) ─────────────────────────────────────────
@pytest.mark.parametrize("campo", sorted(FORBIDDEN_FIELDS))
def test_a_forbidden_field_is_rejected_at_construction(campo):
    datos = _user().to_dict() | {campo: "x"}
    with pytest.raises(SnapshotError, match=campo):
        UserSecuritySnapshot.from_dict(datos)


def test_a_forbidden_field_is_rejected_at_any_depth():
    with pytest.raises(SnapshotError, match="password_hash"):
        assert_no_forbidden({"snapshot": {"extra": [{"password_hash": "h"}]}})
    assert_no_forbidden(_user().to_dict())


def test_an_incomplete_snapshot_is_rejected():
    datos = _user().to_dict()
    del datos["active"]
    with pytest.raises(SnapshotError):
        UserSecuritySnapshot.from_dict(datos)
    with pytest.raises(SnapshotError):
        RoleAssignmentSnapshot.from_dict(_assignment().to_dict() | {"scope_type": "X"})


# ── lo más restrictivo (criterio 7) ────────────────────────────────────────
def test_a_permission_granted_in_one_and_revoked_in_the_other_stays_revoked():
    a = _user(user_overrides=(("CLIENTES.buscar", True),))
    b = _user(user_overrides=(("CLIENTES.buscar", False),))
    assert merge_restrictive(a, b).user_overrides == (("CLIENTES.buscar", False),)
    assert merge_restrictive(b, a).user_overrides == (("CLIENTES.buscar", False),)


def test_a_grant_present_in_only_one_version_does_not_survive():
    a = _user(user_overrides=(("CLIENTES.buscar", True), ("POS.ver", False)))
    b = _user(user_overrides=())
    assert merge_restrictive(a, b).user_overrides == (("POS.ver", False),)


def test_branch_overrides_follow_the_same_rule():
    a = _user(branch_overrides=((S2, "X.y", True), (S3, "X.y", True)))
    b = _user(branch_overrides=((S2, "X.y", False), (S3, "X.y", True)))
    assert merge_restrictive(a, b).branch_overrides == ((S2, "X.y", False), (S3, "X.y", True))


def test_inactive_wins():
    assert merge_restrictive(_user(active=True), _user(active=False)).active is False
    assert merge_restrictive(_role({"A.b"}), _role({"A.b"}, active=False)).active is False


def test_assigned_branches_intersect():
    a = _user(assigned_branch_ids=frozenset({S1, S2}))
    b = _user(assigned_branch_ids=frozenset({S2, S3}))
    assert merge_restrictive(a, b).assigned_branch_ids == frozenset({S2})


def test_different_primary_role_or_home_branch_leaves_none():
    fusion = merge_restrictive(_user(), _user(role_id="otro", home_branch_id=S2))
    assert fusion.role_id is None and fusion.home_branch_id is None


def test_role_codes_intersect_and_keep_the_current_name():
    fusion = merge_restrictive(_role({"A.b", "C.d"}), _role({"C.d", "E.f"}, name="otro"))
    assert fusion.granted_codes == frozenset({"C.d"})
    assert fusion.name == "cajero"


def test_assignment_revocation_wins_and_validity_intersects():
    a = _assignment(valid_from="2026-01-01", valid_until="2026-12-31")
    b = _assignment(valid_from="2026-03-01", valid_until=None, status="REVOKED",
                    revoked_at="2026-02-01T00:00:00+00:00", revoked_by=U)
    fusion = merge_restrictive(a, b)
    assert fusion.status == "REVOKED"
    assert (fusion.valid_from, fusion.valid_until) == ("2026-03-01", "2026-12-31")
    assert fusion.revoked_at == "2026-02-01T00:00:00+00:00"


def test_assignment_with_a_different_scope_is_revoked():
    fusion = merge_restrictive(_assignment(), _assignment(scope_type="ORG_UNIT", scope_id="u1"))
    assert fusion.status == "REVOKED"


def test_only_versions_of_the_same_aggregate_merge():
    with pytest.raises(SnapshotError):
        merge_restrictive(_user(), _user(user_id="otro"))
    with pytest.raises(SnapshotError):
        merge_restrictive(_user(), _role(set()))
