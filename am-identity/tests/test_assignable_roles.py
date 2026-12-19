from am_identity.api.admin_router import _ASSIGNABLE_ROLES, _HUMAN_ROLES


def test_assignable_roles_match_keycloak_catalog():
    assert "am-ops" in _ASSIGNABLE_ROLES
    assert "marketing" in _ASSIGNABLE_ROLES
    assert "access-qa-portal" in _ASSIGNABLE_ROLES
    assert "am-admin" in _ASSIGNABLE_ROLES
    assert "jarvis-viewer" in _ASSIGNABLE_ROLES
    assert "jarvis-operator" in _ASSIGNABLE_ROLES
    assert "jarvis-approver" in _ASSIGNABLE_ROLES
    assert "jarvis-admin" in _ASSIGNABLE_ROLES
    assert "jarvis-prod-approver" in _ASSIGNABLE_ROLES
    assert "service" not in _HUMAN_ROLES
    assert "mkt_pro" not in _HUMAN_ROLES
    assert "platform_admin" not in _HUMAN_ROLES


def test_legacy_portal_names_not_primary_assignables():
    assert "user" not in _ASSIGNABLE_ROLES
    assert "viewer" not in _ASSIGNABLE_ROLES
