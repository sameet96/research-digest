#!/usr/bin/env python3
"""
Daily Research Digest — fully automated.
Fetches fresh papers (Hugging Face daily papers + arXiv cs.CL/cs.IR),
curates the best for NLP / search & retrieval / recsys, and SENDS a styled
HTML email with a PDF attachment via Gmail SMTP.

Env vars:
  GMAIL_ADDRESS      - your Gmail address (sender)
  GMAIL_APP_PASSWORD - 16-char Gmail app password
  ANTHROPIC_API_KEY  - optional; enables Claude-written summaries & "use it" angles
  RECIPIENTS         - optional comma-separated override of recipient list
  DRY_RUN            - set to "1" to skip sending (writes digest.html / digest.pdf locally)
"""
import os, re, json, smtplib
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests

LOCAL_TZ = ZoneInfo("America/New_York")
RECIPIENTS = [r.strip() for r in os.environ.get(
    "RECIPIENTS",
    "sameet.sonawane7@gmail.com,bangadpurva@gmail.com,harikrishnangirikumar@gmail.com"
).split(",") if r.strip()]

TOPIC_KEYWORDS = {
    "Search & Retrieval": ["retrieval", "search", "ranking", "rerank", "rag ",
                           "retrieval-augmented", "dense retriev", "query",
                           "information retrieval", "embedding"],
    "Recommendation Systems": ["recommend", "recsys", "personaliz",
                               "collaborative filtering", "ctr prediction",
                               "user preference", "sequential recommendation"],
    "NLP / LLMs": ["language model", "llm", "nlp", "transformer", "instruction",
                   "prompt", "fine-tun", "text generation", "reasoning",
                   "alignment", "tokeniz", "dialogue"],
}
PILL = {
    "Search & Retrieval": ("#1e7a45", "#e8f5ee", "&#128270;"),
    "Recommendation Systems": ("#b3611a", "#fdf0e6", "&#127919;"),
    "NLP / LLMs": ("#4552b8", "#eef2ff", "&#129504;"),
}
MAX_PAPERS = 8
RECENT_DAYS = 10


# ---------------------------------------------------------------- fetching
def fetch_hf_daily():
    papers = []
    try:
        r = requests.get("https://huggingface.co/api/daily_papers?limit=100", timeout=30)
        r.raise_for_status()
        for item in r.json():
            p = item.get("paper") or {}
            pub = p.get("publishedAt") or item.get("publishedAt") or ""
            try:
                date = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            except ValueError:
                continue
            papers.append({
                "title": re.sub(r"\s+", " ", p.get("title", "")).strip(),
                "abstract": re.sub(r"\s+", " ", p.get("summary", "")).strip(),
                "url": f"https://hf.co/papers/{p.get('id', '')}",
                "date": date,
                "upvotes": p.get("upvotes", 0) or 0,
            })
    except Exception as e:
        print(f"[warn] HF daily papers fetch failed: {e}")
    return papers


def fetch_arxiv():
    papers = []
    url = ("http://export.arxiv.org/api/query?"
           "search_query=cat:cs.IR+OR+cat:cs.CL"
           "&start=0&max_results=40&sortBy=submittedDate&sortOrder=descending")
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in ET.fromstring(r.content).findall("a:entry", ns):
            title = re.sub(r"\s+", " ", e.findtext("a:title", "", ns)).strip()
            papers.append({
                "title": title,
                "abstract": re.sub(r"\s+", " ", e.findtext("a:summary", "", ns)).strip(),
                "url": e.findtext("a:id", "", ns).strip(),
                "date": datetime.fromisoformat(e.findtext("a:published", "", ns).replace("Z", "+00:00")),
                "upvotes": 0,
            })
    except Exception as e:
        print(f"[warn] arXiv fetch failed: {e}")
    return papers


def classify(paper):
    text = (paper["title"] + " " + paper["abstract"]).lower()
    for topic in ("Search & Retrieval", "Recommendation Systems", "NLP / LLMs"):
        if any(k in text for k in TOPIC_KEYWORDS[topic]):
            return topic
    return None


def gather_candidates():
    seen, candidates = set(), []
    now = datetime.now(timezone.utc)
    for p in fetch_hf_daily() + fetch_arxiv():
        key = p["title"].lower()[:80]
        if not p["title"] or key in seen:
            continue
        seen.add(key)
        topic = classify(p)
        if topic:
            p["topic"] = topic
            candidates.append(p)
    recent = [p for p in candidates if (now - p["date"]).days <= RECENT_DAYS]
    if len(recent) < MAX_PAPERS:  # slow week — widen the window
        recent = [p for p in candidates if (now - p["date"]).days <= 3 * RECENT_DAYS]
    recent.sort(key=lambda p: (p["upvotes"], p["date"]), reverse=True)
    return recent[:40]


# ---------------------------------------------------------------- curation
def curate_with_claude(candidates, api_key):
    listing = "\n\n".join(
        f"[{i}] {p['title']} ({p['date'].strftime('%d %b %Y')}, {p['upvotes']} upvotes)\n"
        f"URL: {p['url']}\nAbstract: {p['abstract'][:700]}"
        for i, p in enumerate(candidates)
    )
    prompt = f"""You curate a daily research digest for an applied ML practitioner focused on
NLP/LLMs, search & information retrieval, and recommendation systems. He thinks
application-first: for every paper the key question is "if this is new, how could I use it?"

From the candidate papers below, pick the {MAX_PAPERS} best (novel, interesting, recent;
spread across the three areas when possible). Respond with ONLY valid JSON, no markdown fences:

{{"theme": "<one-sentence observation about a pattern across today's picks>",
 "papers": [{{"index": <candidate index>,
              "topic": "<Search & Retrieval | Recommendation Systems | NLP / LLMs>",
              "summary": "<2-3 plain-language sentences on what is new>",
              "use_it": "<one concrete product/research application sentence>"}}]}}

Candidates:
{listing}"""
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": os.environ.get("CLAUDE_MODEL", "claude-haiku-4-5-20251001"),
              "max_tokens": 3000,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=120,
    )
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"])
    data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    picks = []
    for item in data["papers"][:MAX_PAPERS]:
        p = dict(candidates[int(item["index"])])
        p["topic"] = item.get("topic", p["topic"])
        p["summary"] = item["summary"]
        p["use_it"] = item.get("use_it", "")
        picks.append(p)
    return data.get("theme", ""), picks


def curate_fallback(candidates):
    picks, per_topic = [], {}
    for p in candidates:
        if per_topic.get(p["topic"], 0) >= 4 or len(picks) >= MAX_PAPERS:
            continue
        per_topic[p["topic"]] = per_topic.get(p["topic"], 0) + 1
        q = dict(p)
        sentences = re.split(r"(?<=[.!?])\s+", p["abstract"])
        q["summary"] = " ".join(sentences[:2])
        q["use_it"] = ""
        picks.append(q)
    return "Today's freshest papers across NLP, retrieval, and recsys.", picks


# ---------------------------------------------------------------- rendering
def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_html(theme, picks, date_str):
    sections = []
    for topic in ("Search & Retrieval", "Recommendation Systems", "NLP / LLMs"):
        items = [p for p in picks if p["topic"] == topic]
        if not items:
            continue
        color, bg, emoji = PILL[topic]
        cards = ""
        for p in items:
            use_it = (f'<div style="background:#fdf6e3;border-radius:8px;padding:9px 12px;'
                      f'margin-top:9px;font-family:Arial,sans-serif;font-size:13px;'
                      f'color:#5a4a10;line-height:1.5">&#128161; <b>Use it:</b> {esc(p["use_it"])}</div>'
                      ) if p.get("use_it") else ""
            cards += f"""
   <div style="border:1px solid #ebe8e2;border-radius:10px;padding:14px 16px;margin:10px 0">
    <a href="{p['url']}" style="color:#1e2a4a;font-size:16px;font-weight:bold;text-decoration:none">{esc(p['title'])}</a>
    <div style="font-family:Arial,sans-serif;font-size:11px;color:#999;margin:3px 0 8px">{p['date'].strftime('%d %b %Y')} &middot; <a href="{p['url']}" style="color:#999">paper link</a></div>
    <div style="font-family:Arial,sans-serif;font-size:13.5px;color:#333;line-height:1.55">{esc(p['summary'])}</div>
    {use_it}
   </div>"""
        sections.append(f"""
  <div style="padding:6px 30px">
   <div style="margin:18px 0 4px"><span style="background:{bg};color:{color};font-family:Arial,sans-serif;font-size:12px;font-weight:bold;letter-spacing:1px;text-transform:uppercase;padding:4px 12px;border-radius:999px">{emoji} {esc(topic)}</span></div>{cards}
  </div>""")
    return f"""<div style="background:#f2f0eb;padding:24px 12px;font-family:Georgia,'Times New Roman',serif">
 <div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e5e2db">
  <div style="background:#1e2a4a;background:linear-gradient(135deg,#1e2a4a 0%,#3b4a8c 100%);padding:28px 30px;color:#ffffff">
   <div style="font-size:24px;font-weight:bold">&#128218; Daily Research Digest</div>
   <div style="font-size:13px;color:#c9d1ee;margin-top:4px;font-family:Arial,sans-serif">{date_str} &middot; NLP &middot; Search &amp; Retrieval &middot; RecSys</div>
  </div>
  <div style="padding:22px 30px 8px">
   <div style="background:#fdf6e3;border-left:4px solid #d9a521;border-radius:0 8px 8px 0;padding:12px 14px;font-size:14px;font-family:Arial,sans-serif;color:#5a4a10"><b>&#10024; Today's theme:</b> {esc(theme)}</div>
  </div>{''.join(sections)}
  <div style="background:#f8f7f4;border-top:1px solid #ebe8e2;padding:16px 30px;font-family:Arial,sans-serif;font-size:12px;color:#999;text-align:center">Curated automatically from Hugging Face Papers &amp; arXiv (cs.CL, cs.IR)</div>
 </div>
</div>"""


def build_pdf(theme, picks, date_str, path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate

    st = getSampleStyleSheet()
    title_s = ParagraphStyle("T", parent=st["Title"], fontSize=20, spaceAfter=2,
                             textColor=colors.HexColor("#1e2a4a"))
    sub_s = ParagraphStyle("S", parent=st["Normal"], fontSize=10,
                           textColor=colors.HexColor("#666666"), spaceAfter=12)
    sect_s = ParagraphStyle("Sec", parent=st["Heading1"], fontSize=14, spaceBefore=16, spaceAfter=6)
    pt_s = ParagraphStyle("PT", parent=st["Heading3"], fontSize=11.5, spaceBefore=10,
                          spaceAfter=2, textColor=colors.HexColor("#153a8a"))
    meta_s = ParagraphStyle("M", parent=st["Normal"], fontSize=8.5,
                            textColor=colors.HexColor("#888888"), spaceAfter=4)
    body_s = ParagraphStyle("B", parent=st["Normal"], fontSize=10, leading=13.5, spaceAfter=4)
    angle_s = ParagraphStyle("A", parent=st["Normal"], fontSize=10, leading=13.5, leftIndent=10,
                             borderPadding=5, backColor=colors.HexColor("#fdf6e3"), spaceAfter=6)

    story = [Paragraph("Daily Research Digest", title_s),
             Paragraph(f"{date_str} &middot; NLP &middot; Search &amp; Retrieval &middot; Recommendation Systems", sub_s),
             Paragraph(f"<b>Today's theme:</b> {esc(theme)}", body_s),
             HRFlowable(width="100%", color=colors.HexColor("#dddddd"), spaceAfter=4)]
    for topic in ("Search & Retrieval", "Recommendation Systems", "NLP / LLMs"):
        items = [p for p in picks if p["topic"] == topic]
        if not items:
            continue
        story.append(Paragraph(esc(topic), sect_s))
        for p in items:
            story.append(Paragraph(f'<link href="{p["url"]}" color="#153a8a">{esc(p["title"])}</link>', pt_s))
            story.append(Paragraph(f'{p["date"].strftime("%d %b %Y")} &middot; <link href="{p["url"]}" color="#888888">{esc(p["url"])}</link>', meta_s))
            story.append(Paragraph(esc(p["summary"]), body_s))
            if p.get("use_it"):
                story.append(Paragraph(f'<b>How you could use it:</b> {esc(p["use_it"])}', angle_s))
    SimpleDocTemplate(path, pagesize=letter, topMargin=0.7 * inch,
                      bottomMargin=0.7 * inch).build(story)


def build_plaintext(theme, picks, date_str):
    lines = [f"Daily Research Digest - {date_str}", f"Theme: {theme}", ""]
    for p in picks:
        lines += [f"[{p['topic']}] {p['title']} ({p['date'].strftime('%d %b %Y')})",
                  p["url"], p["summary"]]
        if p.get("use_it"):
            lines.append(f"Use it: {p['use_it']}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- sending
def send_email(subject, html, text, pdf_path):
    sender = os.environ["GMAIL_ADDRESS"]
    password = os.environ["GMAIL_APP_PASSWORD"]
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(RECIPIENTS)
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    with open(pdf_path, "rb") as f:
        msg.add_attachment(f.read(), maintype="application", subtype="pdf",
                           filename=os.path.basename(pdf_path))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(sender, password)
        smtp.send_message(msg)


def main():
    now = datetime.now(LOCAL_TZ)
    date_str = now.strftime("%A, %B %-d, %Y")
    candidates = gather_candidates()
    if not candidates:
        raise SystemExit("No candidate papers found — aborting.")
    print(f"Gathered {len(candidates)} candidates.")

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if api_key:
        try:
            theme, picks = curate_with_claude(candidates, api_key)
            print(f"Claude curated {len(picks)} papers.")
        except Exception as e:
            print(f"[warn] Claude curation failed ({e}); using fallback.")
            theme, picks = curate_fallback(candidates)
    else:
        theme, picks = curate_fallback(candidates)
        print(f"Fallback curation picked {len(picks)} papers.")

    html = build_html(theme, picks, date_str)
    text = build_plaintext(theme, picks, date_str)
    pdf_path = f"research-digest-{now.strftime('%Y-%m-%d')}.pdf"
    build_pdf(theme, picks, date_str, pdf_path)

    subject = f"\U0001F4DA Research Digest — {now.strftime('%b %-d, %Y')}: {theme[:60].rstrip('. ')}"
    if os.environ.get("DRY_RUN") == "1":
        with open("digest.html", "w") as f:
            f.write(html)
        print(f"DRY RUN — wrote digest.html and {pdf_path}; email NOT sent.")
        print(f"Subject would be: {subject}")
        print(f"Recipients would be: {', '.join(RECIPIENTS)}")
        return
    send_email(subject, html, text, pdf_path)
    print(f"Sent digest to {len(RECIPIENTS)} recipients.")


if __name__ == "__main__":
    main()
