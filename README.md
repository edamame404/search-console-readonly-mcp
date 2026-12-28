# search-console-readonly-mcp

A small MCP server that lets Claude and other AI apps read your Google Search Console data. It runs on your
own computer with your own Google credentials.

- **Strictly read-only.** It asks Google for `webmasters.readonly` and has no tool that changes anything.
- **AI search data.** See what AI Overviews and AI Mode bring you, next to your overall figures.
- **Small enough to audit.** Six tools and a few hundred lines of Python. All Google requests are in
  [one file](src/search_console_readonly_mcp/client.py).
- **Several accounts.** Keep clients or companies apart, each with its own sign-in.
- **No telemetry.** The server talks only to Google. Your MCP app does see the results it asks for.

| Tool | What it does |
|---|---|
| `list_accounts` | Accounts set up on this computer |
| `list_properties` | Search Console properties an account can read |
| `search_analytics` | Clicks, impressions, CTR and position, with filters and paging |
| `ai_share` | Share of clicks and impressions from Google's AI features, in total or by date, page, country or device |
| `compare_periods` | Pages, queries, countries or devices that lost or gained the most clicks |
| `inspect_url` | Index status of one page |

## Set up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python if needed.

### 1. Install

```bash
uv tool install git+https://github.com/edamame404/search-console-readonly-mcp@v0.1.0
```

### 2. Get Google credentials

In [Google Cloud](https://console.cloud.google.com/), create or pick a project and enable the
[Google Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com).
Then choose one:

**Sign in with Google** (best for one person)

1. Set up the [OAuth consent screen](https://console.cloud.google.com/auth/overview). With Google Workspace,
   choose **Internal** if only people in your organization will sign in. Otherwise choose **External** and
   add yourself as a test user.
2. Create an [OAuth client](https://console.cloud.google.com/auth/clients) of type **Desktop app** and
   download its JSON file.
3. Sign in:

   ```bash
   search-console-readonly-mcp auth --client-secret ~/Downloads/client_secret.json
   ```

While an External app is in **Testing**, Google ends each sign-in after 7 days. Run `auth` again, or
publish the app in the consent screen settings.

**Service account** (best for a team or a server)

1. Create a [service account](https://console.cloud.google.com/iam-admin/serviceaccounts) and a JSON key.
   It needs no Google Cloud roles.
2. Add the key:

   ```bash
   search-console-readonly-mcp add-service-account ~/Downloads/key.json
   ```

3. In Search Console, open **Settings > Users and permissions** and add the email it prints to each
   property. **Restricted** permission is enough for performance data.

Some organizations block service account keys. If yours does, sign in with Google instead.

### 3. Check it

```bash
search-console-readonly-mcp check
```

### 4. Add it to your app

Claude Code:

```bash
claude mcp add --scope user search-console -- search-console-readonly-mcp
```

Claude Desktop and most other MCP apps use a JSON config. Put in the full path that
`which search-console-readonly-mcp` prints (`where` on Windows):

```json
{
  "mcpServers": {
    "search-console": { "command": "/full/path/to/search-console-readonly-mcp" }
  }
}
```

Restart the app, then ask: *"What share of our Google clicks came from AI features last month?"*

## Several accounts

Give each one a name, then mention it when you ask:

```bash
search-console-readonly-mcp auth --account acme --client-secret ~/Downloads/client_secret.json
```

Without a name, the server uses `SEARCH_CONSOLE_ACCOUNT` if set, then `default`, then the only account there is.

## Reading the numbers

- Final data lags about 2-3 days.
- AI data starts on May 18, 2026. AI Overviews and AI Mode come as one figure.
- AI figures are already part of the overall ones. Do not add them together.
- Google gives no position for AI data, and does not let you group or filter it by query.
- Google hides rare queries, so query rows add up to less than the site total.

Google's reference: [Search Analytics query](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)

## Your credentials

They are stored in `~/.config/search-console-readonly-mcp`, readable only by your user on macOS and Linux.
Set `SEARCH_CONSOLE_MCP_DIR` to use another folder. To remove an account, delete its folder under
`accounts`, then revoke access in your [Google Account](https://myaccount.google.com/connections) or delete
the service account key.

## Development

```bash
uv run pytest
uv run ruff check
```

The tests use a fake Google and need no credentials.

This project is not affiliated with Google. [MIT license](LICENSE).
