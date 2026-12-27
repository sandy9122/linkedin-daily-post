"""Run once on your laptop: python auth_linkedin.py
Opens LinkedIn login and prints the token to paste into GitHub Secrets.
"""
import getpass
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests
import yaml

REDIRECT = "http://localhost:8765/callback"
SCOPES = {"person": "openid profile w_member_social", "organization": "w_organization_social"}


def main():
    cfg = yaml.safe_load((Path(__file__).parent / "config.yaml").read_text(encoding="utf-8"))
    target = cfg["target_type"]
    print(f"Target: {target}\nThis redirect URL must be in your LinkedIn app (Auth tab): {REDIRECT}\n")
    client_id = input("Client ID: ").strip()
    client_secret = getpass.getpass("Client Secret (hidden while typing): ").strip()
    state, result = secrets.token_urlsafe(24), {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            ok = url.path == "/callback" and secrets.compare_digest(q.get("state", ""), state)
            if ok:
                result.update(q)
            self.send_response(200 if ok else 400)
            self.end_headers()
            self.wfile.write(b"Done. Go back to the terminal." if ok else b"Ignored.")

        def log_message(self, *args):
            pass

    server = HTTPServer(("localhost", 8765), Handler)
    link = "https://www.linkedin.com/oauth/v2/authorization?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "state": state, "scope": SCOPES[target]})
    print("Opening the browser. If it does not open, visit:\n" + link)
    webbrowser.open(link)
    while not result:
        server.handle_request()
    server.server_close()
    if "code" not in result:
        raise SystemExit("LinkedIn refused: " + result.get("error_description", result.get("error", "?")))

    r = requests.post("https://www.linkedin.com/oauth/v2/accessToken", timeout=30, data={
        "grant_type": "authorization_code", "code": result["code"], "redirect_uri": REDIRECT,
        "client_id": client_id, "client_secret": client_secret})
    if not r.ok:
        raise SystemExit(f"Token request failed: {r.status_code} {r.text}")
    data = r.json()
    name = "LINKEDIN_REFRESH_TOKEN" if data.get("refresh_token") else "LINKEDIN_ACCESS_TOKEN"
    token = data.get("refresh_token") or data["access_token"]
    life = data.get("refresh_token_expires_in") if data.get("refresh_token") else data.get("expires_in")
    if name == "LINKEDIN_ACCESS_TOKEN":
        print("\nLinkedIn did not give your app a refresh token. Use the access token instead.")
    print(f"\nGitHub secret name:  {name}\nGitHub secret value:\n\n{token}\n")
    if life:
        print("Valid until about", time.strftime("%d %b %Y", time.localtime(time.time() + life)))
    print("Keep it private. Paste it only into GitHub Secrets.")


if __name__ == "__main__":
    main()
