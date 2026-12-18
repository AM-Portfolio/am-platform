"""Business, Market Data, Product, Support, Marketing, Media, and Corp adapters."""

from __future__ import annotations

from typing import Any

from am_mcp_hub.adapters._http_bridge import domain_tool, rest_json

_INTERNAL_DEV = ("team-apps", "am-ops", "am-admin")
_SUPPORT = ("am-ops", "am-admin")
_MARKETING = ("marketing", "am-ops", "am-admin")
_CORP = ("team-apps", "access-corp-docs", "am-ops", "am-admin")


def build_business_and_data_tools() -> list[dict[str, Any]]:
    async def upstox_profile(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "UPSTOX_API_URL",
            "/v2/user/profile",
            default_base_url="https://api.upstox.com",
            token_env="UPSTOX_ACCESS_TOKEN",
        )

    async def upstox_holdings(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "UPSTOX_API_URL",
            "/v2/portfolio/long-term-holdings",
            default_base_url="https://api.upstox.com",
            token_env="UPSTOX_ACCESS_TOKEN",
        )

    async def asrax_product_catalog(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json("GET", "ASRAX_PRODUCT_URL", "/api/products", token_env="ASRAX_PRODUCT_TOKEN")

    async def zoho_cliq_post_message(args: dict[str, Any]) -> dict[str, Any]:
        channel = str(args.get("channel") or "").strip()
        if not channel:
            return {"ok": False, "error": "channel is required"}
        return await rest_json(
            "POST",
            "ZOHO_CLIQ_API_URL",
            f"/api/v2/channelsbyname/{channel}/message",
            default_base_url="https://cliq.zoho.com",
            token_env="ZOHO_OAUTH_TOKEN",
            auth_scheme="Zoho-oauthtoken",
            json_body={"text": args.get("text", "")},
        )

    async def linkedin_profile(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "LINKEDIN_API_URL",
            "/v2/me",
            default_base_url="https://api.linkedin.com",
            token_env="LINKEDIN_ACCESS_TOKEN",
        )

    async def meta_insights(args: dict[str, Any]) -> dict[str, Any]:
        obj_id = str(args.get("object_id") or "me").strip()
        return await rest_json(
            "GET",
            "META_GRAPH_URL",
            f"/v19.0/{obj_id}/insights",
            default_base_url="https://graph.facebook.com",
            token_env="META_ACCESS_TOKEN",
        )

    async def youtube_analytics(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "YOUTUBE_API_URL",
            "/youtube/v3/channels",
            default_base_url="https://www.googleapis.com",
            token_env="YOUTUBE_ACCESS_TOKEN",
            params={"part": "snippet,statistics", "mine": "true"},
        )

    async def stitch_screens(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "STITCH_API_URL",
            "/v1/projects",
            default_base_url="https://stitch.googleapis.com",
            token_env="STITCH_API_KEY",
            params={"filter": args.get("filter", "")},
        )

    async def gemini_media_generate(args: dict[str, Any]) -> dict[str, Any]:
        model = str(args.get("model") or "gemini-2.5-flash-image").strip()
        return await rest_json(
            "POST",
            "GEMINI_API_URL",
            f"/v1beta/models/{model}:generateContent",
            default_base_url="https://generativelanguage.googleapis.com",
            token_env="GEMINI_API_KEY",
            auth_scheme="x-api-key",
            json_body={"contents": [{"parts": [{"text": args.get("prompt", "")}]}]},
        )

    async def asrax_corp_docs(args: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "ASRAX_CORP_URL",
            "/api/docs",
            default_base_url="https://corp.asrax.in",
            token_env="ASRAX_CORP_TOKEN",
            params={"q": args.get("query", "")},
        )

    async def openproject_list_projects(_: dict[str, Any]) -> dict[str, Any]:
        return await rest_json(
            "GET",
            "OPENPROJECT_URL",
            "/api/v3/projects",
            token_env="OPENPROJECT_API_KEY",
        )

    return [
        domain_tool(
            "upstox_profile",
            "Get internal Upstox broker profile (not exposed to am-user)",
            upstox_profile,
            plugin="market-data",
            required_roles=_INTERNAL_DEV,
        ),
        domain_tool(
            "upstox_holdings",
            "Get internal Upstox holdings (not exposed to am-user)",
            upstox_holdings,
            plugin="market-data",
            required_roles=_INTERNAL_DEV,
        ),
        domain_tool(
            "asrax_product_catalog",
            "Get internal Asrax Product catalog",
            asrax_product_catalog,
            plugin="product",
            required_roles=_INTERNAL_DEV,
        ),
        domain_tool(
            "zoho_cliq_post_message",
            "Post a message to a Zoho Cliq channel",
            zoho_cliq_post_message,
            {"channel": {"type": "string"}, "text": {"type": "string"}},
            plugin="support",
            required_roles=_SUPPORT,
            is_write=True,
        ),
        domain_tool(
            "linkedin_profile",
            "Fetch authenticated LinkedIn profile",
            linkedin_profile,
            plugin="marketing",
            required_roles=_MARKETING,
        ),
        domain_tool(
            "meta_insights",
            "Fetch Meta Graph insights",
            meta_insights,
            {"object_id": {"type": "string"}},
            plugin="marketing",
            required_roles=_MARKETING,
        ),
        domain_tool(
            "youtube_analytics",
            "Fetch YouTube channel statistics",
            youtube_analytics,
            plugin="marketing",
            required_roles=_MARKETING,
        ),
        domain_tool(
            "stitch_screens",
            "List Stitch UI projects",
            stitch_screens,
            {"filter": {"type": "string"}},
            plugin="marketing",
            required_roles=_MARKETING,
        ),
        domain_tool(
            "gemini_media_generate",
            "Generate media via Gemini Media API",
            gemini_media_generate,
            {"prompt": {"type": "string"}, "model": {"type": "string"}},
            plugin="data",
            required_roles=("team-data", "marketing", "am-ops", "am-admin"),
            is_write=True,
        ),
        domain_tool(
            "asrax_corp_docs",
            "Search Asrax Corp docs/HR packs",
            asrax_corp_docs,
            {"query": {"type": "string"}},
            plugin="corp",
            required_roles=_CORP,
        ),
        domain_tool(
            "openproject_list_projects",
            "List OpenProject projects",
            openproject_list_projects,
            plugin="corp",
            required_roles=_CORP,
        ),
    ]
