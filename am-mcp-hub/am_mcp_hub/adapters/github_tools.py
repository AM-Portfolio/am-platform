"""Official GitHub MCP-equivalent REST tools for am-mcp-hub (RBAC + mcp:write gated)."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from am_mcp_hub.adapters._http_bridge import domain_tool
from am_mcp_hub.services import local_creds

_GH_READ = ("team-apps", "team-platform", "access-qa-portal", "am-ops", "am-admin")
_GH_WRITE = ("team-apps", "team-platform", "am-ops", "am-admin")
_GH_MERGE = ("team-platform", "am-ops", "am-admin")
_GH_API = "https://api.github.com"


async def _gh_request(
    method: str,
    path: str,
    args: dict[str, Any],
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    token = str(args.get("token") or "").strip() or local_creds.resolve_env_secret(
        "GITHUB_TOKEN", "GITHUB_PERSONAL_ACCESS_TOKEN"
    )
    if not token:
        return {"ok": False, "error": "No GitHub token (set GITHUB_TOKEN or GITHUB_PERSONAL_ACCESS_TOKEN)"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.request(
            method,
            f"{_GH_API}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "am-mcp-hub/1.0",
            },
            params={k: v for k, v in (params or {}).items() if v is not None},
            json=json_body,
        )
    ctype = (resp.headers.get("content-type") or "").lower()
    body = resp.json() if "json" in ctype and resp.text else resp.text
    return {"ok": resp.status_code < 300, "status": resp.status_code, "body": body}


def _repo_args(args: dict[str, Any]) -> tuple[str, str]:
    owner = str(args.get("owner") or "AM-Portfolio").strip()
    repo = str(args.get("repo") or "").strip()
    return owner, repo


def build_github_tools() -> list[dict[str, Any]]:
    async def github_whoami(args: dict[str, Any]) -> dict[str, Any]:
        return await _gh_request("GET", "/user", args)

    async def github_list_repos(args: dict[str, Any]) -> dict[str, Any]:
        org = str(args.get("org") or "AM-Portfolio").strip()
        return await _gh_request(
            "GET",
            f"/orgs/{org}/repos",
            args,
            params={"per_page": args.get("per_page", 30), "sort": args.get("sort", "updated")},
        )

    async def github_get_repo(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request("GET", f"/repos/{owner}/{repo}", args)

    async def github_search_code(args: dict[str, Any]) -> dict[str, Any]:
        return await _gh_request(
            "GET",
            "/search/code",
            args,
            params={"q": args.get("q", ""), "per_page": args.get("per_page", 20)},
        )

    async def github_search_issues(args: dict[str, Any]) -> dict[str, Any]:
        return await _gh_request(
            "GET",
            "/search/issues",
            args,
            params={"q": args.get("q", ""), "per_page": args.get("per_page", 20)},
        )

    async def github_get_file_contents(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        path = str(args.get("path") or "").lstrip("/")
        return await _gh_request(
            "GET",
            f"/repos/{owner}/{repo}/contents/{path}",
            args,
            params={"ref": args.get("ref")},
        )

    async def github_list_branches(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request("GET", f"/repos/{owner}/{repo}/branches", args, params={"per_page": args.get("per_page", 30)})

    async def github_list_commits(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "GET",
            f"/repos/{owner}/{repo}/commits",
            args,
            params={"sha": args.get("sha"), "per_page": args.get("per_page", 20)},
        )

    async def github_list_issues(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "GET",
            f"/repos/{owner}/{repo}/issues",
            args,
            params={"state": args.get("state", "open"), "per_page": args.get("per_page", 30)},
        )

    async def github_get_issue(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request("GET", f"/repos/{owner}/{repo}/issues/{args.get('issue_number')}", args)

    async def github_create_issue(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "POST",
            f"/repos/{owner}/{repo}/issues",
            args,
            json_body={"title": args.get("title"), "body": args.get("body", ""), "labels": args.get("labels") or []},
        )

    async def github_update_issue(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        payload = {k: args[k] for k in ("title", "body", "state", "labels") if k in args}
        return await _gh_request("PATCH", f"/repos/{owner}/{repo}/issues/{args.get('issue_number')}", args, json_body=payload)

    async def github_add_issue_comment(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "POST",
            f"/repos/{owner}/{repo}/issues/{args.get('issue_number')}/comments",
            args,
            json_body={"body": args.get("body", "")},
        )

    async def github_list_pulls(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            args,
            params={"state": args.get("state", "open"), "per_page": args.get("per_page", 30)},
        )

    async def github_get_pull(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request("GET", f"/repos/{owner}/{repo}/pulls/{args.get('pull_number')}", args)

    async def github_create_pull(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "POST",
            f"/repos/{owner}/{repo}/pulls",
            args,
            json_body={
                "title": args.get("title"),
                "head": args.get("head"),
                "base": args.get("base", "main"),
                "body": args.get("body", ""),
            },
        )

    async def github_merge_pull(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "PUT",
            f"/repos/{owner}/{repo}/pulls/{args.get('pull_number')}/merge",
            args,
            json_body={"merge_method": args.get("merge_method", "merge")},
        )

    async def github_list_workflows(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request("GET", f"/repos/{owner}/{repo}/actions/workflows", args)

    async def github_list_workflow_runs(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs",
            args,
            params={"branch": args.get("branch"), "per_page": args.get("per_page", 15)},
        )

    async def github_trigger_workflow(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        wf = args.get("workflow_id")
        return await _gh_request(
            "POST",
            f"/repos/{owner}/{repo}/actions/workflows/{wf}/dispatches",
            args,
            json_body={"ref": args.get("ref", "main"), "inputs": args.get("inputs") or {}},
        )

    async def github_create_branch(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        return await _gh_request(
            "POST",
            f"/repos/{owner}/{repo}/git/refs",
            args,
            json_body={"ref": f"refs/heads/{args.get('branch')}", "sha": args.get("sha")},
        )

    async def github_create_or_update_file(args: dict[str, Any]) -> dict[str, Any]:
        owner, repo = _repo_args(args)
        path = str(args.get("path") or "").lstrip("/")
        content_b64 = base64.b64encode(str(args.get("content") or "").encode("utf-8")).decode()
        payload: dict[str, Any] = {
            "message": args.get("message", f"Update {path}"),
            "content": content_b64,
            "branch": args.get("branch", "main"),
        }
        if args.get("sha"):
            payload["sha"] = args["sha"]
        return await _gh_request("PUT", f"/repos/{owner}/{repo}/contents/{path}", args, json_body=payload)

    return [
        domain_tool("github_whoami", "Return authenticated GitHub user", github_whoami, {"token": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_list_repos", "List GitHub repositories for an org", github_list_repos, {"org": {"type": "string"}, "per_page": {"type": "integer"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_get_repo", "Get repository metadata", github_get_repo, {"owner": {"type": "string"}, "repo": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_search_code", "Search code across GitHub repositories", github_search_code, {"q": {"type": "string"}, "per_page": {"type": "integer"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_search_issues", "Search GitHub issues and PRs", github_search_issues, {"q": {"type": "string"}, "per_page": {"type": "integer"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_get_file_contents", "Read a file or directory from a GitHub repo", github_get_file_contents, {"owner": {"type": "string"}, "repo": {"type": "string"}, "path": {"type": "string"}, "ref": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_list_branches", "List branches in a GitHub repository", github_list_branches, {"owner": {"type": "string"}, "repo": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_list_commits", "List commits on a branch", github_list_commits, {"owner": {"type": "string"}, "repo": {"type": "string"}, "sha": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_list_issues", "List issues in a GitHub repository", github_list_issues, {"owner": {"type": "string"}, "repo": {"type": "string"}, "state": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_get_issue", "Get a GitHub issue by number", github_get_issue, {"owner": {"type": "string"}, "repo": {"type": "string"}, "issue_number": {"type": "integer"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_create_issue", "Create a GitHub issue", github_create_issue, {"owner": {"type": "string"}, "repo": {"type": "string"}, "title": {"type": "string"}, "body": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_update_issue", "Update a GitHub issue", github_update_issue, {"owner": {"type": "string"}, "repo": {"type": "string"}, "issue_number": {"type": "integer"}, "state": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_add_issue_comment", "Comment on a GitHub issue or PR", github_add_issue_comment, {"owner": {"type": "string"}, "repo": {"type": "string"}, "issue_number": {"type": "integer"}, "body": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_list_pulls", "List pull requests in a GitHub repository", github_list_pulls, {"owner": {"type": "string"}, "repo": {"type": "string"}, "state": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_get_pull", "Get pull request details", github_get_pull, {"owner": {"type": "string"}, "repo": {"type": "string"}, "pull_number": {"type": "integer"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_create_pull", "Create a pull request", github_create_pull, {"owner": {"type": "string"}, "repo": {"type": "string"}, "title": {"type": "string"}, "head": {"type": "string"}, "base": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_merge_pull", "Merge a pull request", github_merge_pull, {"owner": {"type": "string"}, "repo": {"type": "string"}, "pull_number": {"type": "integer"}, "merge_method": {"type": "string"}}, plugin="developer", required_roles=_GH_MERGE, is_write=True),
        domain_tool("github_list_workflows", "List GitHub Actions workflows", github_list_workflows, {"owner": {"type": "string"}, "repo": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_list_workflow_runs", "List GitHub Actions workflow runs", github_list_workflow_runs, {"owner": {"type": "string"}, "repo": {"type": "string"}, "branch": {"type": "string"}}, plugin="developer", required_roles=_GH_READ),
        domain_tool("github_trigger_workflow", "Dispatch a GitHub Actions workflow", github_trigger_workflow, {"owner": {"type": "string"}, "repo": {"type": "string"}, "workflow_id": {"type": "string"}, "ref": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_create_branch", "Create a branch in a GitHub repository", github_create_branch, {"owner": {"type": "string"}, "repo": {"type": "string"}, "branch": {"type": "string"}, "sha": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
        domain_tool("github_create_or_update_file", "Commit a file update in a GitHub repository", github_create_or_update_file, {"owner": {"type": "string"}, "repo": {"type": "string"}, "path": {"type": "string"}, "message": {"type": "string"}, "content": {"type": "string"}, "branch": {"type": "string"}}, plugin="developer", required_roles=_GH_WRITE, is_write=True),
    ]
