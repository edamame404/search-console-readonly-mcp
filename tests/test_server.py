import asyncio
import json
import stat

import httpx
import pytest
from google.auth.exceptions import RefreshError

from search_console_readonly_mcp import auth, client, server
from search_console_readonly_mcp.auth import SearchConsoleError

SITE = "sc-domain:example.com"
WEEK = {"site": SITE, "start_date": "2026-12-08", "end_date": "2026-12-14"}


def row(clicks, impressions, *keys, position=None):
    r = {"clicks": clicks, "impressions": impressions, "ctr": clicks / impressions if impressions else 0}
    return r | ({"keys": list(keys)} if keys else {}) | ({"position": position} if position else {})


@pytest.fixture
def google(monkeypatch):
    """Fake Google: set .reply to a function of the request; sent requests are kept in .bodies."""
    class Fake:
        bodies, requests, sleeps = [], [], []
        reply = staticmethod(lambda body: {"rows": []})

    fake = Fake()
    fake.bodies, fake.requests, fake.sleeps = [], [], []

    def handler(request):
        body = json.loads(request.content) if request.content else None
        fake.requests.append(request)
        fake.bodies.append(body)
        r = fake.reply(body)
        return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)

    monkeypatch.setattr(client, "http", httpx.Client(base_url=client.BASE, transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(client, "resolve_account", lambda name="": name or "default")
    monkeypatch.setattr(client, "access_token", lambda name: "test-token")
    monkeypatch.setattr(client, "sleep", fake.sleeps.append)
    return fake


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setenv("SEARCH_CONSOLE_MCP_DIR", str(tmp_path))
    monkeypatch.delenv("SEARCH_CONSOLE_ACCOUNT", raising=False)
    return tmp_path


def call(tool, **args):
    """Call through the MCP server, so schemas and error passing are tested too."""
    from mcp import Client

    async def run():
        async with Client(server.mcp) as c:
            r = await c.call_tool(tool, args)
            return r.is_error, r.content[0].text
    return asyncio.run(run())


def test_only_read_access():
    assert auth.SCOPES == ["https://www.googleapis.com/auth/webmasters.readonly"]


def test_every_tool_is_marked_read_only():
    from mcp import Client

    async def run():
        async with Client(server.mcp) as c:
            return (await c.list_tools()).tools
    tools = asyncio.run(run())
    assert {t.name for t in tools} == {"list_accounts", "list_properties", "search_analytics", "ai_share",
                                       "compare_periods", "inspect_url"}
    assert all(t.annotations.read_only_hint for t in tools)


def test_ordinary_query(google):
    google.reply = lambda b: {"rows": [row(5, 100, "2026-12-08", position=3.456)]}
    error, text = call("search_analytics", **WEEK)
    assert not error
    assert text.splitlines()[:2] == ["date\tclicks\timpressions\tctr\tposition", "2026-12-08\t5\t100\t5.00%\t3.46"]
    assert "scope" not in google.bodies[0]
    assert "sc-domain%3Aexample.com" in str(google.requests[0].url)


def test_ai_query_has_scope_and_no_position(google):
    google.reply = lambda b: {"rows": [row(5, 100, "2026-12-08")]}
    error, text = call("search_analytics", **WEEK, scope="generativeAi")
    assert not error and "position" not in text
    assert google.bodies[0]["scope"] == "generativeAi"


@pytest.mark.parametrize("search_type", ["discover", "googleNews"])
def test_types_without_position(google, search_type):
    google.reply = lambda b: {"rows": [row(5, 100, "2026-12-08")]}
    error, text = call("search_analytics", **WEEK, search_type=search_type)
    assert not error and "position" not in text


@pytest.mark.parametrize("args, message", [
    ({"dimensions": ["page", "query"]}, "does not provide queries"),
    ({"filters": ["query contains shoes"]}, "does not provide queries"),
    ({"dimensions": ["searchAppearance"]}, "searchAppearance"),
    ({"search_type": "image"}, "AI data exists only"),
    ({"start_date": "2026-04-01", "end_date": "2026-04-30"}, "starts on 2026-05-18"),
])
def test_ai_limits_are_explained_without_calling_google(google, args, message):
    error, text = call("search_analytics", **{**WEEK, "scope": "generativeAi", **args})
    assert error and message in text and google.requests == []


@pytest.mark.parametrize("args, message", [
    ({"start_date": "2026-02-30"}, "real dates"),
    ({"start_date": "2026-12-20"}, "after end_date"),
    ({"filters": ["page /blog/"]}, "Filter not understood"),
    ({"filters": ["page like /blog/"]}, "Filter not understood"),
    ({"dimensions": ["hour"]}, "hourly_all"),
])
def test_bad_input_is_refused(google, args, message):
    error, text = call("search_analytics", **{**WEEK, **args})
    assert error and message in text and google.requests == []


def test_filter_value_may_contain_spaces(google):
    call("search_analytics", **WEEK, filters=["query contains running shoes"])
    assert google.bodies[0]["dimensionFilterGroups"][0]["filters"] == [
        {"dimension": "query", "operator": "contains", "expression": "running shoes"}]


def test_ai_share(google):
    ai = [row(1, 50, "/a"), row(4, 10, "/b"), row(1, 5, "/c")]
    total = [row(10, 100, "/a"), row(8, 100, "/b"), row(9, 9, "/d")]
    google.reply = lambda b: {"rows": ai if b.get("scope") else total}
    error, text = call("ai_share", **WEEK, group_by="page")
    lines = text.splitlines()
    assert not error
    assert lines[1] == "/b\t4\t8\t50.00%\t10\t100\t10.00%"
    assert lines[2] == "/a\t1\t10\t10.00%\t50\t100\t50.00%"
    assert lines[3] == "/c\t1\t-\t-\t5\t-\t-"
    assert "1 rows have no overall figure" in text


def test_ai_share_total_without_ai_traffic(google):
    google.reply = lambda b: {"rows": [] if b.get("scope") else [row(10, 100)]}
    assert call("ai_share", **WEEK)[1].splitlines()[1] == "0\t10\t0.00%\t0\t100\t0.00%"


def test_ai_share_refuses_dates_before_launch(google):
    error, text = call("ai_share", site=SITE, start_date="2026-05-01", end_date="2026-06-01")
    assert error and "2026-05-18" in text


def test_compare_periods(google):
    now = [row(5, 50, "/a"), row(9, 90, "/b"), row(3, 30, "/new")]
    old = [row(20, 60, "/a"), row(2, 20, "/b"), row(6, 10, "/gone")]
    google.reply = lambda b: {"rows": now if b["startDate"] == "2026-12-08" else old}
    _, losses = call("compare_periods", **WEEK)
    assert [line.split("\t")[0] for line in losses.splitlines()[1:3]] == ["/a", "/gone"]
    assert "Before: 2026-12-01 to 2026-12-07" in losses
    _, gains = call("compare_periods", **WEEK, show="gains")
    assert [line.split("\t")[0] for line in gains.splitlines()[1:3]] == ["/b", "/new"]


def test_query_all_reads_every_page(google, monkeypatch):
    monkeypatch.setattr(client, "PAGE", 2)
    data = [row(1, 1, str(i)) for i in range(5)]
    google.reply = lambda b: {"rows": data[b["startRow"]:b["startRow"] + b["rowLimit"]]}
    assert client.query_all("", SITE, {}) == (data, False)
    assert client.query_all("", SITE, {}, max_rows=4) == (data[:4], True)


def test_retries_then_succeeds(google):
    replies = [httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(503), {"siteEntry": []}]
    google.reply = lambda b: replies.pop(0)
    assert client.sites("") == []
    assert google.sleeps == [7.0, 2.0]


def test_gives_up_after_four_tries(google):
    google.reply = lambda b: httpx.Response(503, json={"error": {"message": "busy"}})
    with pytest.raises(SearchConsoleError, match="503: busy"):
        client.sites("")
    assert len(google.requests) == client.ATTEMPTS


def test_permission_error_is_not_retried(google):
    google.reply = lambda b: httpx.Response(403, json={"error": {"message": "no access"}})
    error, text = call("list_properties")
    assert error and "403: no access" in text and len(google.requests) == 1


def add_account(config, name, file="token.json"):
    folder = config / "accounts" / name
    folder.mkdir(parents=True)
    (folder / file).write_text("{}")


def test_choosing_an_account(config, monkeypatch):
    with pytest.raises(SearchConsoleError, match="No account is set up"):
        auth.resolve_account()
    add_account(config, "acme")
    assert auth.resolve_account() == "acme"
    add_account(config, "globex", "service_account.json")
    assert auth.list_accounts() == {"acme": "OAuth", "globex": "service account"}
    with pytest.raises(SearchConsoleError, match="Several accounts"):
        auth.resolve_account()
    monkeypatch.setenv("SEARCH_CONSOLE_ACCOUNT", "globex")
    assert auth.resolve_account() == "globex"
    assert auth.resolve_account("acme") == "acme"
    with pytest.raises(SearchConsoleError, match="No account named"):
        auth.resolve_account("other")


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".hidden"])
def test_account_names_cannot_leave_the_folder(config, name):
    with pytest.raises(SearchConsoleError):
        auth.account_dir(name)


def test_credentials_are_private(config):
    path = config / "accounts" / "acme" / "token.json"
    auth.write_private(path, "secret")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_expired_sign_in_says_what_to_do(config, monkeypatch):
    add_account(config, "acme")

    class Expired:
        valid = False

        def refresh(self, request):
            raise RefreshError("invalid_grant")

    monkeypatch.setattr(auth.Credentials, "from_authorized_user_file", lambda *a: Expired())
    with pytest.raises(SearchConsoleError, match="auth --account acme"):
        auth.access_token("acme")
