"""Prompt, Gemini call and draft validation."""
import difflib
import re
import time

import requests

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

PROMPT = """You are a senior LinkedIn content strategist and B2B copywriter writing for Innovative AI Solutions (AI agents, automation, generative AI, custom software, web and mobile apps, CRM/ERP, cloud, data analytics, chatbots, API integration, n8n workflows). Audience: CEOs, founders, SME owners, CTOs, operations heads in India, USA, UK, Australia, UAE, Japan and Europe.
Today's topic: {topic}. Example industry: {industry}. Voice: {voice}.
Write 150-250 words in natural, conversational, professional English. Open with a specific line about the business problem; vary structure and opening every day. Explain the operational or financial impact, give practical steps the reader can use without buying anything, include one realistic example clearly labelled hypothetical ("Imagine a..."), end with a relevant question or soft call to action, and add 2-4 relevant hashtags. Short mobile-friendly paragraphs.
Never invent statistics, research, news, clients, testimonials, projects or achievements. Never invent personal experience: no made-up meetings, conversations, client work or "leaders tell me" claims, and do not state a job title. No engagement bait, aggressive selling, heavy jargon or excessive emojis. Never use: {banned}. Plain text only, no markdown, no bullet symbols, no title, no introduction.
If you cannot follow these rules, return only REVIEW_REQUIRED. Otherwise return only the final post."""

HASHTAG = re.compile(r"(?<![\w#])#([A-Za-z][A-Za-z0-9]*)(?!\w)")
STATS = re.compile(r"\d\s?%|\bper ?cent\b|\b(stud(y|ies)|research|surveys?|reports?) "
                   r"(shows?|says?|finds?|found|suggests?)\b|\baccording to\b", re.I)
INVENTED = re.compile(
    r"\b(when|whenever|every time) (i|we) (speak|talk|meet|work|chat|sit)\b"
    r"|\b(i|we)( have|'ve)?( recently| often| just| regularly)? (spoke|spoken|met|talked|helped|worked|seen|saw|audited)\b"
    r"|\b(clients?|leaders?|founders?|ceos?|owners?|customers?|partners?) (often |always )?(tell|told|ask|asked) (me|us)\b"
    r"|\b(i|we) (often |always |regularly |frequently |keep |usually )?(see|seeing|hear|hearing|notice)\b"
    r"|\b(one of )?(my|our) (recent |own )?(clients?|customers?)\b|\bas (a|the) (founder|ceo)\b", re.I)
MARKDOWN = re.compile(r"\*\*|__|`|^\s{0,3}#{1,6}\s|^\s*[-*+\u2022]\s|\[[^\]]+\]\([^)]+\)", re.M)


class GeminiError(Exception):
    pass


def first_line(text):
    return next((l.strip() for l in text.splitlines() if l.strip()), "")


def _norm(text):
    return re.sub(r"\s+", " ", text.replace("\u2019", "'").replace("-", " ")).lower().strip()


def build_prompt(cfg, topic, industry, log, feedback=None):
    prompt = PROMPT.format(
        topic=topic, industry=industry, voice=cfg["voices"][cfg["target_type"]],
        banned=", ".join(f'"{p}"' for p in cfg["banned_phrases"]))
    posted = [e for e in log if e.get("post_urn")]
    same = [e["first_line"] for e in posted
            if e["topic"] == topic and e["industry"] == industry]
    if same:
        prompt += ("\n\nThis topic and industry were already posted. Take a clearly different angle, "
                   "example and structure. Previous openings:\n" + "\n".join(same))
    recent = [e["first_line"] for e in posted[-10:] if e["first_line"] not in same]
    if recent:
        prompt += "\n\nDo not open like any of these recent posts:\n" + "\n".join(recent)
    if feedback:
        prompt += "\n\nYour previous draft was rejected. Fix these problems: " + "; ".join(feedback)
    return prompt


def validate(text, cfg, log):
    """Return a list of problems; an empty list means the draft is fine."""
    problems = []
    tags = HASHTAG.findall(text)
    words = len(HASHTAG.sub("", text).split())
    if not cfg["min_words"] <= words <= cfg["max_words"]:
        problems.append(f"{words} words, must be {cfg['min_words']}-{cfg['max_words']}")
    if not cfg["min_hashtags"] <= len(tags) <= cfg["max_hashtags"]:
        problems.append(f"{len(tags)} hashtags, must be {cfg['min_hashtags']}-{cfg['max_hashtags']}")
    for phrase in cfg["banned_phrases"]:
        if _norm(phrase) in _norm(text):
            problems.append(f'banned phrase "{phrase}"')
    if MARKDOWN.search(text):
        problems.append("markdown or bullet symbols found, use plain text")
    if cfg.get("block_statistics") and STATS.search(text):
        problems.append("contains a statistic or research claim, remove it")
    if INVENTED.search(text.replace("\u2019", "'")):
        problems.append("claims personal experience, conversations or clients, write it as general advice")
    if not re.search(r"\bimagine\b|\bhypothetical", text, re.I):
        problems.append('example must be labelled hypothetical, for example "Imagine a..."')
    if len(text) > 3000:
        problems.append("longer than LinkedIn's 3000 characters")
    hook = _norm(first_line(text))
    for entry in log:
        if entry.get("post_urn") and difflib.SequenceMatcher(
                None, hook, _norm(entry["first_line"])).ratio() > 0.8:
            problems.append("opening line repeats an earlier post")
            break
    return problems


def call_gemini(prompt, api_key, models):
    """Try each model; retry 429/5xx up to 3 times with backoff."""
    errors = []
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": 8192}}
    for model in models:
        for attempt in range(4):
            try:
                r = requests.post(GEMINI_URL.format(model), json=body, timeout=120,
                                  headers={"x-goog-api-key": api_key})
                status = r.status_code
            except requests.RequestException as e:
                r, status = None, type(e).__name__
            if status == 200:
                cand = (r.json().get("candidates") or [{}])[0]
                parts = cand.get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if text and cand.get("finishReason") in (None, "STOP"):
                    print(f"Gemini model used: {model}")
                    return text
                errors.append(f"{model}: no usable text ({cand.get('finishReason')})")
                break
            if r is None or status == 429 or status >= 500:
                if attempt < 3:
                    time.sleep(5 * 3 ** attempt)   # 5s, 15s, 45s
                    continue
            errors.append(f"{model}: {status}")
            break
    raise GeminiError("; ".join(errors))


def write_post(cfg, topic, industry, log, api_key):
    """Return (draft, problems). Two attempts at most."""
    problems, text = None, ""
    for _ in range(2):
        text = call_gemini(build_prompt(cfg, topic, industry, log, problems),
                           api_key, cfg["gemini_models"])
        if "REVIEW_REQUIRED" in text:
            return text, ["Gemini returned REVIEW_REQUIRED"]
        problems = validate(text, cfg, log)
        if not problems:
            return text, []
        print("Draft rejected:", "; ".join(problems))
    return text, problems
