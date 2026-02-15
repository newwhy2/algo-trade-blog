from __future__ import annotations

import argparse
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow


SCOPE = "https://www.googleapis.com/auth/blogger"


def main() -> None:
    p = argparse.ArgumentParser(description="Get Google OAuth refresh token for Blogger API (Installed App flow).")
    p.add_argument(
        "--client-secrets",
        default="client_secret.json",
        help="Path to OAuth client secrets JSON downloaded from Google Cloud.",
    )
    p.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Local port for OAuth redirect (loopback).",
    )
    args = p.parse_args()

    secrets_path = Path(args.client_secrets)
    if not secrets_path.exists():
        raise SystemExit(f"Client secrets not found: {secrets_path}")

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), scopes=[SCOPE])
    # prompt='consent' helps ensure a refresh_token is returned even if previously granted.
    creds = flow.run_local_server(port=args.port, access_type="offline", prompt="consent")

    payload = {
        "scope": SCOPE,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        # Do not print client_secret.
    }

    if not payload["refresh_token"]:
        raise SystemExit(
            "No refresh_token was returned. Try again with a different browser profile or revoke access and retry."
        )

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()

