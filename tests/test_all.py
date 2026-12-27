import datetime as dt, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
import requests
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import content, linkedin, main, yaml

CFG = yaml.safe_load((ROOT / "config.yaml").read_text())
GOOD = ("Your team types the same order twice.\n\n" + "Imagine a shop that copies data by hand (daily). " * 20
        + "\n\nWhat would you fix first?\n\n#Automation #Operations")
NOW = dt.datetime(2026, 12, 28, 9, 0)


class R:
    def __init__(s, code=200, body=None, headers=None):
        s.status_code, s.body, s.headers, s.ok = code, body if body is not None else {}, headers or {}, code < 400
        s.text = str(body)
    def json(s): return s.body
    def raise_for_status(s): pass


def gem(t): return R(200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": t}]}}]})


class Net:
    """Fake internet."""
    def __init__(s, gemini, refresh=200, post=None):
        s.gemini, s.refresh, s.post_result = list(gemini), refresh, post or R(201, {}, {"x-restli-id": "urn:li:share:1"})
        s.posts, s.issues, s.puts, s.prompts = [], [], [], []
    def post(s, url, **k):
        if "generativelanguage" in url:
            s.prompts.append(k["json"]["contents"][0]["parts"][0]["text"]); return s.gemini.pop(0)
        if url.endswith("accessToken"):
            return R(s.refresh, {"access_token": "T", "refresh_token_expires_in": 86400 * 200})
        if "initializeUpload" in url: return R(200, {"value": {"uploadUrl": "https://up", "image": "urn:li:image:9"}})
        if url.endswith("/posts"):
            s.posts.append(k["json"])
            if isinstance(s.post_result, Exception): raise s.post_result
            return s.post_result
        if url.endswith("/issues"): s.issues.append(k["json"]); return R(201)
        raise AssertionError(url)
    def put(s, url, **k): s.puts.append(len(k["data"])); return R(201)
    def get(s, url, **k):
        if url.endswith("userinfo"): return R(200, {"sub": "abc"})
        if "rest/images" in url: return R(403)
        if url.endswith("/issues"): return R(200, [])
        raise AssertionError(url)


class Tests(unittest.TestCase):
    def go(self, net, live=True, log=None, **kw):
        cfg = {**CFG, "publish_enabled": live}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.json"; p.write_text(json.dumps(log or []))
            env = dict(GEMINI_API_KEY="k", LINKEDIN_REFRESH_TOKEN="r", GITHUB_REPOSITORY="a/b", GITHUB_TOKEN="g")
            real = yaml.safe_load
            load = lambda t: (lambda x: cfg if "gemini_models" in x else x)(real(t))
            with mock.patch.object(main, "LOG", p), mock.patch.dict(os.environ, env), \
                 mock.patch("requests.post", net.post), mock.patch("requests.get", net.get), \
                 mock.patch("requests.put", net.put), mock.patch("time.sleep"), mock.patch.object(main.yaml, "safe_load", load):
                code = main.run(now=NOW, **kw)
            return code, json.loads(p.read_text())

    def test_live(self):
        n = Net([gem(GOOD)]); code, log = self.go(n)
        self.assertEqual((code, log[0]["status"], log[0]["post_urn"]), (0, "posted", "urn:li:share:1"))
        b = n.posts[0]
        self.assertEqual(b["author"], "urn:li:person:abc"); self.assertEqual(b["content"]["media"]["id"], "urn:li:image:9")
        self.assertIn(r"\(daily\)", b["commentary"]); self.assertIn("\n#Automation", b["commentary"])
        self.assertGreater(n.puts[0], 1000)

    def test_dry_and_switch_off(self):
        for kw in (dict(dry_run=True), dict(live=False)):
            n = Net([gem(GOOD)]); code, log = self.go(n, **kw)
            self.assertEqual((code, log, n.posts, n.puts), (0, [], [], []))

    def test_retry_and_model_fallback(self):
        n = Net([R(429), R(503), gem(GOOD)]); self.assertEqual(self.go(n)[0], 0)
        n = Net([R(404), gem(GOOD)]); self.assertEqual(self.go(n)[0], 0)
        n = Net([R(429)] * 12); code, log = self.go(n)
        self.assertEqual((code, n.posts, len(n.issues), log[0]["status"]), (1, [], 1, "gemini_failed"))

    def test_review(self):
        for g in ([gem("REVIEW_REQUIRED")], [gem("too short"), gem("**bad**")]):
            n = Net(g); _, log = self.go(n)
            self.assertEqual((n.posts, len(n.issues), log[0]["status"], n.gemini), ([], 1, "review_required", []))

    def test_auth_failed(self):
        n = Net([gem(GOOD)], refresh=400); code, _ = self.go(n)
        self.assertEqual((code, n.posts), (1, [])); self.assertIn("re-authorize", n.issues[0]["title"])

    def test_timeout_not_reposted(self):
        n = Net([gem(GOOD)], post=requests.Timeout()); _, log = self.go(n)
        self.assertEqual((len(n.posts), log[0]["status"]), (1, "unknown"))
        n = Net([]); self.go(n, log=log); self.assertEqual(n.posts, [])

    def test_repeat_hook(self):
        old = [dict(date="2025-12-28", topic="Protecting customer data with AI tools", industry="professional services",
                    post_urn="x", status="posted", first_line="Your team types the same order twice.")]
        n = Net([gem(GOOD), gem(GOOD.replace("Your team types the same order twice.", "Who can see your client files?"))])
        code, log = self.go(n, log=old)
        self.assertEqual((code, len(log)), (0, 2)); self.assertIn("different angle", n.prompts[0])

    def test_rules(self):
        bad = lambda t: content.validate(t, CFG, [])
        self.assertEqual(bad(GOOD), [])
        for x in ("In today\u2019s digital landscape", "a game-changer", "saves 40%", "- item", "studies show", "When I speak with managing partners, they hesitate", "Founders often tell me this", "We helped a firm", "we see a recurring challenge", "our client\u2019s team"):
            self.assertTrue(bad(GOOD.replace("\n\nWhat", "\n" + x + "\n\nWhat")), x)

    def test_plan_and_images(self):
        plan = yaml.safe_load((ROOT / "topics.yaml").read_text())
        self.assertEqual((sorted(plan["topics"]), sorted(plan["industries"])), (list(range(1, 32)), list(range(1, 13))))
        for i in range(1, 32):
            self.assertEqual((ROOT / f"images/{i}.png").read_bytes()[:4], b"\x89PNG")


unittest.main()
