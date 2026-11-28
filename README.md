# MailMate — Student Mail Tracker

MailMate reads your Gmail inbox and automatically sorts it into the things a
student actually cares about:

| Category | Examples |
|---|---|
| 💼 **Jobs** | company jobs & internships — Applied, Interview, Offer, Rejected |
| 🎓 **Competitive Exams** | GATE, CAT, JEE, GRE — registration, admit card, result |
| 📘 **Online Courses** | NPTEL, SWAYAM, Coursera, Udemy — assignments, exams, certificates |
| 🏛️ **Government Exams** | SSC, UPSC, IBPS, RRB, Railways — notification, admit card, result |
| 📚 **Study / Academic** | college/university mail — exams, results, assignments |

Spam and promotions are detected and **ignored** (counted, never stored).

> Inspired by the *ApplyFlow* job tracker, but rebuilt for a final-year B.Tech
> student who also tracks exams and courses. **No AI** is used — it works with
> rules and keyword matching, so it's fast, free and private.

---

## Tech stack

- **Backend:** Python + FastAPI
- **Email:** Gmail over IMAP (standard library — `imaplib`)
- **Database:** SQLite (a single file, nothing to install)
- **Frontend:** plain HTML + CSS + JavaScript (no build step)

```
student-mail-tracker/
├── backend/
│   ├── main.py          # web server + REST API
│   ├── imap_client.py   # reads Gmail over IMAP
│   ├── classifier.py    # the rule-based "brain" (categories + status)
│   ├── extractor.py     # pulls out dates, company, exam name, links
│   ├── pipeline.py      # ties it all together
│   ├── database.py      # SQLite setup
│   ├── config.py        # reads settings from .env
│   └── requirements.txt
└── frontend/
    ├── index.html
    ├── styles.css
    └── app.js
```

---

## Setup (Windows)

### 1. Get a Gmail App Password
1. Turn on **2-Step Verification**: <https://myaccount.google.com/security>
2. Create an **App Password**: <https://myaccount.google.com/apppasswords>
3. Copy the 16-character code.

### 2. Configure
```bash
cd backend
copy .env.example .env        # (PowerShell: Copy-Item .env.example .env)
```
Open `.env` and fill in `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`.

### 3. Install & run
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
uvicorn main:app --reload
```

### 4. Open the app
Go to <http://127.0.0.1:8000> and click **Sync Now**.

---

## How the classification works (no AI)

1. **Who sent it?** Known sender domains (greenhouse.io, nptel.ac.in,
   ssc.nic.in …) strongly hint the category.
2. **What words are in it?** Each category has a keyword list; every match adds
   points. Spammy words subtract points.
3. **Highest score wins** (if it beats the spam penalty and a small threshold).
4. **Status** inside the category is detected from words
   (e.g. "admit card" → *Admit card*, "unfortunately" → *Rejected*).
5. **Details** (date, organization, title, link) are pulled out with regex.

If nothing matches strongly, the email is marked *not relevant* and ignored —
its content is never saved (privacy).

You can correct any mistake from the UI (open an email → edit/delete).

---

## Privacy & safety

- The app only **reads** your mailbox (IMAP read-only) — it never sends,
  deletes, or modifies email.
- Non-relevant mail is **counted but never stored**.
- Your app password lives only in `backend/.env`, which is git-ignored.

---

## Notes / future ideas

- Group multiple emails about the same job/exam into one "application".
- Auto-sync on a timer instead of a manual button.
- Add a calendar view and export deadlines to Google Calendar.
- Swap the rule-based brain for an AI model later (the code is structured so
  only `classifier.py` would change).
