from am_mcp_hub.adapters.registry import is_tool_allowed
from am_mcp_hub.services.auth import AuthContext
from am_mcp_hub.services.role_catalog import (
    HUMAN_ASSIGNABLE_ROLES,
    ROLE_JARVIS_ADMIN,
    ROLE_JARVIS_OPERATOR,
    ROLE_JARVIS_VIEWER,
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
    assert ROLE_JARVIS_VIEWER in HUMAN_ASSIGNABLE_ROLES
    assert ROLE_JARVIS_OPERATOR in HUMAN_ASSIGNABLE_ROLES
    assert ROLE_JARVIS_ADMIN in HUMAN_ASSIGNABLE_ROLES


def test_jarvis_viewer_denied_operator_tool():
    tool = {
        "name": "jarvis_start_mission",
        "required_roles": (ROLE_JARVIS_OPERATOR,),
        "required_scope": "mcp:tools",
        "visibility": "internal",
    }
    viewer = AuthContext(
        subject="u1",
        org_slug="asrax",
        roles=(ROLE_JARVIS_VIEWER,),
        scopes=("mcp:read", "mcp:tools"),
    )
    operator = AuthContext(
        subject="u2",
        org_slug="asrax",
        roles=(ROLE_JARVIS_OPERATOR,),
        scopes=("mcp:read", "mcp:tools"),
    )
    assert is_tool_allowed(viewer, tool) is False
    assert is_tool_allowed(operator, tool) is True


def test_am_user_only_does_not_get_am_viewer():
    roles = normalize_roles(["am-user", "default-roles-am-dev-realm", "offline_access"])
    assert roles == ("am-user",)
