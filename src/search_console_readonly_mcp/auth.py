"""Named accounts, each signed in with Google OAuth or a service account key.

Layout of the config folder (override with SEARCH_CONSOLE_MCP_DIR):
    accounts/<name>/client_secret.json + token.json    OAuth sign-in
    accounts/<name>/service_account.json               service account
"""
import json
import os
import re
import tempfile
from pathlib import Path

from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
COMMAND = "search-console-readonly-mcp"


class SearchConsoleError(Exception):
    """A problem the user can act on. The message is shown as is."""


def config_dir() -> Path:
    default = "~/.config/search-console-readonly-mcp"
    return Path(os.environ.get("SEARCH_CONSOLE_MCP_DIR") or default).expanduser()


def account_dir(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise SearchConsoleError("Account names use only letters, numbers, '-' and '_'.")
    return config_dir() / "accounts" / name


def write_private(path: Path, text: str) -> None:
    """Write atomically; the file is readable by the current user only."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent)  # mkstemp creates the file with mode 600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def list_accounts() -> dict[str, str]:
    """Account name -> 'service account' or 'OAuth', for accounts that are ready to use."""
    root = config_dir() / "accounts"
    found = {}
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if (d / "service_account.json").exists():
            found[d.name] = "service account"
        elif (d / "token.json").exists():
            found[d.name] = "OAuth"
    return found


def resolve_account(name: str = "") -> str:
    """The named account, else SEARCH_CONSOLE_ACCOUNT, else 'default', else the only one there is."""
    accounts = list_accounts()
    name = name or os.environ.get("SEARCH_CONSOLE_ACCOUNT", "")
    if name:
        if name not in accounts:
            known = ", ".join(accounts) or "none"
            raise SearchConsoleError(f"No account named '{name}'. Accounts set up: {known}.")
        return name
    if not accounts:
        raise SearchConsoleError(f"No account is set up yet. In a terminal, run: {COMMAND} auth --help")
    if "default" in accounts:
        return "default"
    if len(accounts) == 1:
        return next(iter(accounts))
    raise SearchConsoleError(f"Several accounts are set up; say which one to use: {', '.join(accounts)}.")


def access_token(name: str) -> str:
    folder = account_dir(name)
    key, token = folder / "service_account.json", folder / "token.json"
    try:
        if key.exists():
            creds = service_account.Credentials.from_service_account_file(str(key), scopes=SCOPES)
            creds.refresh(Request())
            return creds.token
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if not creds.valid:
            creds.refresh(Request())
            write_private(token, creds.to_json())
        return creds.token
    except RefreshError as e:
        if key.exists():
            raise SearchConsoleError(f"Google rejected the service account key for '{name}': {e}") from e
        raise SearchConsoleError(
            f"The Google sign-in for '{name}' has expired or was revoked. In a terminal, run: "
            f"{COMMAND} auth --account {name}  (If this happens every 7 days, your Google Cloud app is in "
            "'Testing'; see the README.)"
        ) from e
    except (GoogleAuthError, ValueError, OSError) as e:
        raise SearchConsoleError(f"Could not use the credentials for '{name}': {e}") from e


def sign_in(name: str, client_secret: Path | None) -> None:
    """Browser sign-in. The client file is kept, so signing in again needs no path."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    folder = account_dir(name)
    if (folder / "service_account.json").exists():
        raise SearchConsoleError(f"'{name}' already uses a service account. Pick another --account name.")
    saved = folder / "client_secret.json"
    source = client_secret.expanduser() if client_secret else saved
    if not source.exists():
        raise SearchConsoleError(f"No OAuth client file at {source}. Pass it with --client-secret FILE.")
    text = source.read_text()
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        raise SearchConsoleError(f"{source} is not valid JSON.") from e
    if "installed" not in config:
        raise SearchConsoleError("The OAuth client must be of type 'Desktop app'.")
    creds = InstalledAppFlow.from_client_config(config, SCOPES).run_local_server(port=0)
    write_private(saved, text)
    write_private(folder / "token.json", creds.to_json())


def add_service_account(name: str, key_file: Path) -> str:
    """Copy a service account key into the config folder and return its email."""
    folder = account_dir(name)
    if (folder / "token.json").exists():
        raise SearchConsoleError(f"'{name}' already uses OAuth. Pick another --account name.")
    try:
        text = key_file.expanduser().read_text()
        data = json.loads(text)
        service_account.Credentials.from_service_account_info(data, scopes=SCOPES)
    except (OSError, ValueError, GoogleAuthError) as e:
        raise SearchConsoleError(f"{key_file} is not a usable service account key: {e}") from e
    write_private(folder / "service_account.json", text)
    return data["client_email"]
