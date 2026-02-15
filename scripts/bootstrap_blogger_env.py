from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import socket
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from pathlib import Path

import requests
from google_auth_oauthlib.flow import InstalledAppFlow


SCOPE = "https://www.googleapis.com/auth/blogger"
TOKEN_URL = "https://oauth2.googleapis.com/token"
BLOGS_URL = "https://www.googleapis.com/blogger/v3/users/self/blogs"


def _pick_free_port(preferred: int, fallback_from: int = 8765, fallback_to: int = 8790) -> int:
    # If preferred is non-zero, try it first.
    candidates = [preferred] if preferred else []
    candidates += list(range(fallback_from, fallback_to + 1))
    seen: set[int] = set()
    for port in candidates:
        if port <= 0 or port in seen:
            continue
        seen.add(port)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise SystemExit("Could not find a free localhost port for OAuth callback.")


def _read_client_secrets(path: Path) -> tuple[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    section = payload.get("installed") or payload.get("web") or {}
    client_id = str(section.get("client_id", "")).strip()
    client_secret = str(section.get("client_secret", "")).strip()
    if not client_id or not client_secret:
        raise SystemExit("client_secret.json missing client_id/client_secret")
    return client_id, client_secret


def _fetch_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    resp = requests.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code >= 300:
        raise SystemExit(f"token refresh failed: {resp.status_code} {resp.text[:200]}")
    token = resp.json().get("access_token")
    if not token:
        raise SystemExit("token refresh response missing access_token")
    return str(token)


def _fetch_blogs(access_token: str) -> list[dict]:
    resp = requests.get(
        BLOGS_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=30,
    )
    if resp.status_code >= 300:
        raise SystemExit(f"blogs list failed: {resp.status_code} {resp.text[:200]}")
    items = resp.json().get("items") or []
    return list(items)


def _upsert_env(env_path: Path, key: str, value: str) -> None:
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    pat = re.compile(rf"^\s*{re.escape(key)}\s*=")
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if pat.match(line):
            new_lines.append(f"{key}={value}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="Bootstrap .env for Blogger posting (refresh_token + blog_id).")
    p.add_argument("--client-secrets", default="client_secret.json")
    p.add_argument("--env-path", default=".env")
    p.add_argument("--port", type=int, default=0, help="Local port for OAuth callback. 0 = auto-pick.")
    p.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not auto-open a browser. Save/print the authorization URL and wait for localhost redirect.",
    )
    p.add_argument(
        "--timeout-seconds",
        type=int,
        default=300,
        help="How long to wait for the OAuth redirect to localhost.",
    )
    args = p.parse_args()

    root = Path(__file__).resolve().parent.parent
    secrets_path = (root / args.client_secrets).resolve() if not Path(args.client_secrets).is_absolute() else Path(args.client_secrets)
    env_path = (root / args.env_path).resolve() if not Path(args.env_path).is_absolute() else Path(args.env_path)

    if not secrets_path.exists():
        raise SystemExit(f"Client secrets not found: {secrets_path}")

    client_id, client_secret = _read_client_secrets(secrets_path)

    port = _pick_free_port(args.port)

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), scopes=[SCOPE])

    # IMPORTANT: Do NOT call run_local_server after generating auth_url with authorization_url.
    # run_local_server generates its own state internally; mixing the two triggers CSRF state mismatch.
    # We implement a minimal local callback server so state stays consistent and we can save the URL to a file.
    redirect_uri = f"http://127.0.0.1:{port}/"
    flow.redirect_uri = redirect_uri
    auth_url, state = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
    )

    auth_path = root / "auth_url.txt"
    auth_path.write_text(auth_url + "\n", encoding="utf-8")
    print(f"Saved authorization URL to: {auth_path}")
    print(f"Redirect URI: {redirect_uri}")
    print("Open the URL in your browser. After consent, it will redirect to localhost and this script will continue.")
    print(auth_url)

    if not args.no_browser:
        try:
            webbrowser.open(auth_url, new=2)
        except Exception:
            pass

    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if "error" in qs:
                result["error"] = qs.get("error", [""])[0]
            if "code" in qs:
                result["code"] = qs.get("code", [""])[0]
            if "state" in qs:
                result["state"] = qs.get("state", [""])[0]

            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"The authentication flow has completed. You may close this window.\n")

        def log_message(self, format, *args):  # noqa: A002
            return

    httpd = HTTPServer(("127.0.0.1", port), Handler)

    def serve_one():
        httpd.handle_request()
        httpd.server_close()

    t = threading.Thread(target=serve_one, daemon=True)
    t.start()

    deadline = time.time() + int(args.timeout_seconds)
    while time.time() < deadline:
        if result.get("error"):
            raise SystemExit(f"OAuth error: {result['error']}")
        if result.get("code"):
            break
        time.sleep(0.1)

    if not result.get("code"):
        raise SystemExit(f"Timed out waiting for OAuth redirect. Open {auth_path} and try again.")

    if result.get("state") and state and result["state"] != state:
        # This should not happen unless the user opened a different URL/tab.
        raise SystemExit("CSRF state mismatch. Close all OAuth tabs and retry using the latest auth_url.txt.")

    flow.fetch_token(code=result["code"])
    creds = flow.credentials

    refresh_token = str(creds.refresh_token or "").strip()
    if not refresh_token:
        raise SystemExit("No refresh_token returned. Revoke app access and retry.")

    access_token = _fetch_access_token(client_id, client_secret, refresh_token)
    blogs = _fetch_blogs(access_token)
    if not blogs:
        raise SystemExit("No Blogger blogs returned for this Google account.")

    # Choose the first blog by default.
    blog_id = str(blogs[0].get("id", "")).strip()
    if not blog_id:
        raise SystemExit("Blog list response missing blog id.")

    _upsert_env(env_path, "GOOGLE_CLIENT_ID", client_id)
    _upsert_env(env_path, "GOOGLE_CLIENT_SECRET", client_secret)
    _upsert_env(env_path, "GOOGLE_REFRESH_TOKEN", refresh_token)
    _upsert_env(env_path, "BLOGGER_BLOG_ID", blog_id)

    # Print only non-secret info.
    print(f".env updated: {env_path}")
    print(f"Blogs found: {len(blogs)}")
    for b in blogs[:5]:
        print(f"- {b.get('name','(no name)')} | id={b.get('id','')} | url={b.get('url','')}")
    if len(blogs) > 5:
        print("(more blogs omitted)")


if __name__ == "__main__":
    main()
