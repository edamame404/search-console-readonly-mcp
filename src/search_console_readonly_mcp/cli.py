"""Command line: run the server, or set up accounts."""
import argparse
import sys
from pathlib import Path

from . import auth


def _check() -> int:
    from . import client

    failed = 0
    for name, kind in auth.list_accounts().items():
        try:
            print(f"{name} ({kind}): OK, {len(client.sites(name))} properties")
        except auth.SearchConsoleError as e:
            failed = 1
            print(f"{name} ({kind}): {e}")
    if not auth.list_accounts():
        failed = 1
        print(f"No account is set up yet. Run: {auth.COMMAND} auth --help")
    return failed


def main() -> None:
    p = argparse.ArgumentParser(prog=auth.COMMAND, description="Read-only Google Search Console MCP server. "
                                "Without a command, it runs the server for an MCP app.")
    sub = p.add_subparsers(dest="command")
    a = sub.add_parser("auth", help="sign in with Google in the browser")
    a.add_argument("--client-secret", type=Path, metavar="FILE",
                   help="OAuth client JSON (Desktop app) from Google Cloud; only needed the first time")
    a.add_argument("--account", default="default", help="name for this account (default: %(default)s)")
    s = sub.add_parser("add-service-account", help="add a service account key")
    s.add_argument("key_file", type=Path)
    s.add_argument("--account", default="default", help="name for this account (default: %(default)s)")
    sub.add_parser("check", help="test every account")
    args = p.parse_args()

    try:
        if args.command == "auth":
            auth.sign_in(args.account, args.client_secret)
            print(f"Signed in. Account '{args.account}' is ready.")
        elif args.command == "add-service-account":
            email = auth.add_service_account(args.account, args.key_file)
            print(f"Added '{args.account}'. In Search Console, add this email as a user of each property:\n{email}")
        elif args.command == "check":
            sys.exit(_check())
        else:
            from .server import mcp

            mcp.run(transport="stdio")
    except auth.SearchConsoleError as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
