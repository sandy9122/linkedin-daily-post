"""LinkedIn OAuth, Images API and Posts API."""
import re
import time

import requests

from content import HASHTAG

OAUTH = "https://www.linkedin.com/oauth/v2/"
API = "https://api.linkedin.com/"


class AuthError(Exception):
    pass


class LinkedInError(Exception):
    pass


def _check(r, what):
    if r.status_code in (401, 403):
        raise AuthError(f"{what}: HTTP {r.status_code} {r.text[:300]}")
    if not r.ok:
        raise LinkedInError(f"{what}: HTTP {r.status_code} {r.text[:300]}")
    return r


def get_token(env):
    """Return (access_token, days_until_you_must_reauthorize or None)."""
    app = {"client_id": env.get("LINKEDIN_CLIENT_ID"),
           "client_secret": env.get("LINKEDIN_CLIENT_SECRET")}
    if env.get("LINKEDIN_REFRESH_TOKEN"):
        r = requests.post(OAUTH + "accessToken", timeout=30, data={
            "grant_type": "refresh_token", "refresh_token": env["LINKEDIN_REFRESH_TOKEN"], **app})
        if r.status_code >= 500 or r.status_code == 429:
            raise LinkedInError(f"Token refresh: HTTP {r.status_code}")
        if not r.ok:
            raise AuthError(f"Token refresh failed: HTTP {r.status_code}")
        data = r.json()
        left = data.get("refresh_token_expires_in")
        return data["access_token"], left // 86400 if left else None
    if env.get("LINKEDIN_ACCESS_TOKEN"):
        token, days = env["LINKEDIN_ACCESS_TOKEN"], None
        r = requests.post(OAUTH + "introspectToken", timeout=30, data={"token": token, **app})
        if r.ok:
            info = r.json()
            if info.get("active") is False:
                raise AuthError("LinkedIn access token has expired or was revoked")
            if info.get("expires_at"):
                days = int((info["expires_at"] - time.time()) // 86400)
        return token, days
    raise AuthError("No LINKEDIN_REFRESH_TOKEN or LINKEDIN_ACCESS_TOKEN secret is set")


def escape(text):
    """Escape LinkedIn 'little text' reserved characters but keep real hashtags."""
    out, pos = [], 0
    for m in HASHTAG.finditer(text):
        out += [_esc(text[pos:m.start()]), m.group(0)]
        pos = m.end()
    return "".join(out) + _esc(text[pos:])


def _esc(s):
    return re.sub(r"([\\|{}@\[\]()<>#*_~])", r"\\\1", s)


class Client:
    def __init__(self, token, version):
        self.auth = {"Authorization": f"Bearer {token}"}
        self.headers = {**self.auth, "Linkedin-Version": str(version),
                        "X-Restli-Protocol-Version": "2.0.0"}

    def author(self, cfg):
        if cfg["target_type"] == "organization":
            return cfg["organization_urn"]
        if cfg.get("person_urn"):
            return cfg["person_urn"]
        r = _check(requests.get(API + "v2/userinfo", headers=self.auth, timeout=30), "Profile lookup")
        return "urn:li:person:" + r.json()["sub"]

    def upload_image(self, owner, path):
        r = _check(requests.post(API + "rest/images?action=initializeUpload", timeout=30,
                                 headers=self.headers,
                                 json={"initializeUploadRequest": {"owner": owner}}), "Image init")
        value = r.json()["value"]
        with open(path, "rb") as f:
            _check(requests.put(value["uploadUrl"], data=f.read(), timeout=120,
                                headers={**self.auth, "Content-Type": "image/png"}), "Image upload")
        for _ in range(10):
            time.sleep(3)
            r = requests.get(API + "rest/images/" + value["image"], headers=self.headers, timeout=30)
            if not r.ok:          # w_member_social cannot read image status; just give it time
                time.sleep(10)
                break
            status = r.json().get("status")
            if status == "AVAILABLE":
                break
            if status == "PROCESSING_FAILED":
                raise LinkedInError("LinkedIn could not process the image")
        return value["image"]

    def create_post(self, author, text, image_urn, alt):
        # Never retried: after a timeout the post may already be live.
        r = _check(requests.post(API + "rest/posts", headers=self.headers, timeout=60, json={
            "author": author, "commentary": escape(text), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "content": {"media": {"id": image_urn, "altText": alt}},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}), "Create post")
        return r.headers.get("x-restli-id") or "unknown"
