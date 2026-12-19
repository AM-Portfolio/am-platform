from am_platform_security import authorize_request, is_env_action_allowed


def test_am_platform_security_per_env_rbac():
    assert is_env_action_allowed("prod", ["am-user"], "finance", is_write=False) is True
    assert is_env_action_allowed("dev", ["am-user"], "finance", is_write=False) is False
    assert is_env_action_allowed("prod", ["am-user"], "market-data", is_write=False) is False

    d_dev = authorize_request("dev", ["team-apps"], "developer", method="POST")
    assert d_dev.allowed is True

    d_prod = authorize_request("prod", ["team-apps"], "developer", method="POST")
    assert d_prod.allowed is False
    assert d_prod.reason == "write_denied_in_prod"
