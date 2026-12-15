from am_mcp_hub.services.role_catalog import (
    HUMAN_ASSIGNABLE_ROLES,
    is_am_admin,
    normalize_roles,
)


def test_normalize_aliases():
    roles = normalize_roles(["mkt_pro", "operator", "platform_admin"])
    assert "marketing" in roles
    assert "am-ops" in roles
    assert "am-admin" in roles
    assert "mkt_pro" not in roles


def test_am_admin_detect():
    assert is_am_admin(("am-admin", "am-viewer")) is True
    assert is_am_admin(normalize_roles(["platform_admin"])) is True
    assert is_am_admin(("am-ops", "am-viewer")) is False


def test_viewer_injected():
    roles = normalize_roles(["team-apps"])
    assert "am-viewer" in roles
    assert "team-apps" in roles


def test_unknown_role_kept_without_elevating():
    roles = normalize_roles(["custom-role"])
    assert "custom-role" in roles
    assert is_am_admin(roles) is False


def test_human_assignable_excludes_service():
    assert "service" not in HUMAN_ASSIGNABLE_ROLES
    assert "am-ops" in HUMAN_ASSIGNABLE_ROLES
    assert "marketing" in HUMAN_ASSIGNABLE_ROLES
    assert "mkt_pro" not in HUMAN_ASSIGNABLE_ROLES
