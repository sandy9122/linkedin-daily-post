# Daily LinkedIn auto-post ($0)

Roz subah 9:00 AM IST ke aas-paas ek LinkedIn post: Gemini text likhta hai, `images/{day}.png` attach hoti hai, GitHub Actions publish karta hai.

**Abhi yeh OFF hai.** Jab tak `config.yaml` mein `publish_enabled: true` nahi karoge, LinkedIn par kuch post nahi hoga.

## Setup

### 1. Gemini key (free)
1. https://aistudio.google.com/apikey kholo aur **Create API key** dabao.
2. Billing account **mat** jodo. Bina billing ke paisa kat hi nahi sakta; limit khatam hone par sirf error aata hai.
3. Free tier par bheja gaya text Google apne products improve karne mein use kar sakta hai. Yahan sirf topic aur prompt jaata hai, koi client data nahi.

### 2. LinkedIn developer app
1. https://www.linkedin.com/developers/apps par **Create app**. App ko ek company page se link karna padta hai.
2. **Products** tab mein apne target ke hisaab se add karo:

| `target_type` | Products | Kaun login kare |
|---|---|---|
| `person` | Share on LinkedIn **aur** Sign In with LinkedIn using OpenID Connect | Jiski profile par post karna hai |
| `organization` | Community Management API | Company page ka admin |

   Community Management API ke liye LinkedIn aam taur par alag app maangta hai, isliye dono target ek hi app mein mat jodo.
3. **Auth** tab > Authorized redirect URLs mein yeh add karo: `http://localhost:8765/callback`
4. Wahin se Client ID aur Client Secret milenge.

### 3. LinkedIn token
**Aasaan tareeka (browser mein, `person` target):**
1. https://www.linkedin.com/developers/tools/oauth/token-generator kholo aur apna app chuno.
2. `openid`, `profile`, `w_member_social` tick karo > **Request access token** > **Allow**.
3. Token copy karke GitHub secret `LINKEDIN_ACCESS_TOKEN` mein daalo.

**Dusra tareeka (laptop par script):** `config.yaml` mein sahi `target_type` rakho, phir:
```
pip install -r requirements.txt
python auth_linkedin.py
```
Script secret ka naam aur value dono print karegi.

### 4. GitHub Secrets
Repo > Settings > Secrets and variables > Actions > **New repository secret**

- `GEMINI_API_KEY`
- `LINKEDIN_ACCESS_TOKEN` (ya `LINKEDIN_REFRESH_TOKEN`, agar script ne woh diya ho)
- `LINKEDIN_CLIENT_ID` aur `LINKEDIN_CLIENT_SECRET`: refresh token ke saath zaroori. Access token ke saath optional, par inke bina expiry se pehle warning nahi milegi.

Secrets kabhi code, issue ya chat mein mat daalo. Repo public hai.

### 5. Dry run
Actions > **Daily LinkedIn post** > Run workflow > `dry_run` ON. Log mein draft aur image ka naam dikhega. Sirf Gemini key ho tab bhi yeh chalega.

### 6. Go live
`config.yaml` mein `publish_enabled: true` karke commit karo. Agle din se roz post hoga. Aaj hi pehla post chahiye to Run workflow mein `dry_run` OFF karke chalao.

## Token expire hone par
LinkedIn refresh token sirf approved partner apps ko deta hai:

- **Refresh token mila:** lagbhag 365 din chalega.
- **Sirf access token mila:** lagbhag 60 din chalega, yaani har 2 mahine mein step 3 dobara.

Expiry se 10 din pehle GitHub Issue khulega. Tab step 3 dobara karo, secret update karo, issue band karo.

## Pause
- Actions > Daily LinkedIn post > `...` > **Disable workflow**, ya
- `config.yaml` mein `publish_enabled: false`

## Issue khula hai, matlab?

| Issue | Kya karna hai |
|---|---|
| Review needed | Draft rules mein fail hua. Theek karke khud LinkedIn par daal do. |
| Gemini failed | Free limit ya model problem. `gemini_models` mein current model daalo. |
| LinkedIn login failed | Step 3 dobara karo. |
| LinkedIn post failed | Issue mein reason padho. "May be live" likha ho to pehle profile check karo. |

Notification ke liye repo par **Watch > All activity** rakho.

## Dhyan rakhna
- GitHub ka schedule thoda late ho sakta hai aur kabhi-kabhi run skip bhi ho sakta hai. Exact 9:00 ki guarantee nahi hai.
- LinkedIn API version (`linkedin_version`) saal mein ek baar badhao.
- Repo public hai, isliye drafts, logs aur issues sabko dikhte hain.
- `block_statistics: true` "40%" ya "studies show" jaise draft rok deta hai, kyunki woh aksar invented hote hain.
- Local test: `python tests/test_all.py`. Apna draft check: `python src/main.py --dry-run --draft-file draft.txt`

## Files
```
.github/workflows/daily-post.yml   schedule + manual run
config.yaml                        target, model, rules, on/off
topics.yaml                        31 topics, 12 industries
src/main.py                        daily flow
src/content.py                     prompt, Gemini, validation
src/linkedin.py                    token, image upload, post
auth_linkedin.py                   laptop par login
images/1.png ... 31.png
posted_log.json                    history
```
