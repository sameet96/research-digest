# Daily Research Digest — fully automated

Runs in GitHub's cloud every morning: pulls fresh papers from Hugging Face Papers and arXiv (cs.CL, cs.IR), curates the best for **NLP / LLMs, search & retrieval, and recommendation systems**, then **sends** a styled HTML email with a PDF attachment to your recipient list. No app needs to be open — it just arrives.

## Setup (one time, ~10 minutes)

### 1. Create the repo
Create a new GitHub repository (private is fine) and upload everything in this folder, keeping the structure:

```
digest.py
requirements.txt
.github/workflows/digest.yml
```

### 2. Create a Gmail app password
The script sends from your Gmail via SMTP, which needs an app password (your normal password won't work):

1. Go to your Google Account → **Security** → make sure **2-Step Verification** is on.
2. Go to https://myaccount.google.com/apppasswords
3. Create one named e.g. "research-digest" and copy the 16-character password.

### 3. Add repository secrets
In the repo: **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Value |
|---|---|
| `GMAIL_ADDRESS` | sameet.sonawane7@gmail.com |
| `GMAIL_APP_PASSWORD` | the 16-char app password |
| `ANTHROPIC_API_KEY` | *(optional but recommended)* API key from console.anthropic.com — enables Claude-written summaries and "Use it" application angles. Without it, the digest falls back to trimmed paper abstracts. Cost is roughly a cent per day with the default Haiku model. |

### 4. Test it
Repo → **Actions** tab → "Daily Research Digest" → **Run workflow**. Within a couple of minutes the email should land in all three inboxes (check spam the first time). The PDF is attached and also saved as a run artifact.

### 5. Done
It now runs daily at **7:00 AM EDT** (11:00 UTC). Notes:

- GitHub cron is UTC, so when clocks change in November the run shifts to 6 AM ET; edit the cron in `.github/workflows/digest.yml` to `0 12 * * *` if that matters.
- GitHub may delay scheduled runs by a few minutes under load.
- GitHub disables schedules in repos with no activity for 60 days — a reminder email arrives first; just click "keep workflow enabled" or push any commit.

## Customizing

- **Recipients:** edit the `RECIPIENTS` default in `digest.py` (or set a `RECIPIENTS` secret with a comma-separated list).
- **Topics:** edit `TOPIC_KEYWORDS` and the arXiv categories in `fetch_arxiv()` (e.g. add `cs.LG`).
- **Paper count / recency:** `MAX_PAPERS` and `RECENT_DAYS` at the top of `digest.py`.
- **Model:** set a `CLAUDE_MODEL` env var in the workflow (defaults to Haiku for cost).

## Local test without sending

```bash
pip install -r requirements.txt
DRY_RUN=1 python digest.py     # writes digest.html + the PDF locally, sends nothing
```
