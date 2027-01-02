# TaskFlow — ATF AI Challenge warmup · Team Glanris

A to-do list web app with user accounts, shared lists and an AI helper that breaks a task into steps.

## Live app and test account

- **Live URL:** https://glanris-taskflow.onrender.com
- **Repository:** https://github.com/M3NSA001/glanris-taskflow
- **Test account for judges:** email `judge@glanris.app`, password `Judge-2027` (has two lists with open, done and overdue items). Please don't delete it or change its password. Judges can also sign up with their own email in under 30 seconds.

> The free host sleeps when idle, so the first page load can take up to a minute. After that it is fast.

## What a first-time user can do

Sign up, get a starter list with three hints, add an item, tick it off and see it move to the bottom with a strike-through. No instructions needed.

## Core features

**Accounts**
- Sign up with name, email and password; log in and log out.
- Sessions survive page refreshes and end on logout or after 7 days.
- Signed-out visitors only see the login screen and cannot reach any list data.
- Clear messages for wrong credentials, an email already in use, empty fields and short passwords.

**Lists**
- Create, rename (click the title) and delete lists, with a confirmation before deleting.
- Each list shows how many items are still open.
- Users see only their own lists and lists shared with them.

**Items**
- Add, edit (click the text), tick off and untick, and delete items.
- Done items are struck through and move to the bottom.
- Data is stored on the server in PostgreSQL, so it is the same on every browser and device.
- One user can never read or change another user's data, even by editing ids in the URL or API call (tested).

## Extras beyond the brief

| Feature | Notes |
| --- | --- |
| Share a list | The owner adds teammates by email; they can add and tick items but not rename or delete the list; members can leave. |
| AI: break into steps | In an item's details, one click asks Google's Gemini 3.5 Flash model for 3 to 6 concrete steps and inserts them under the item. Hidden when no key is set. |
| Due dates | "Due today", "Due tomorrow" and "Overdue · 3 days" labels, plus an Overdue filter. |
| Priority | Low, normal or high, with a high-priority tag. |
| Notes | Free-text notes per item. |
| Drag and drop | Reorder items and lists; Alt + Up/Down does the same from the keyboard. |
| Undo | Undo after deleting or ticking off an item. |
| Filters and search | All, Open, Done and Overdue filters; search across every list ( / key ). |
| Progress bar | Percentage done for each list. |
| Clear completed | Removes all done items after a confirmation. |
| Export | Download any list as CSV. |
| Account settings | Change password; delete account and all owned data. |
| Dark mode | Follows the device setting, with a toggle. |
| Mobile | Lists move into a slide-out menu on small screens. |
| Accessibility | Labelled controls, keyboard shortcuts (n for new item, / for search), visible focus, screen-reader announcements, reduced-motion support. |
| Automated tests | 21 tests covering sign-up, login, rate limits, data isolation, sharing, ordering and more, run on every push against SQLite and PostgreSQL. |

## Security

- Passwords hashed with bcrypt (cost 12); never stored or logged in plain text.
- Session tokens are random, stored only as SHA-256 hashes, sent in an HttpOnly, SameSite cookie (Secure over HTTPS).
- Five failed logins for an email trigger a 15-minute wait.
- Every request that changes data must carry a custom header, which blocks cross-site request forgery.
- Strict Content-Security-Policy, no inline scripts, and all user text rendered as text, not HTML.
- Every list and item query checks the owner or share; other users get "not found".
- Secrets (database URL, AI key) live in environment variables, never in the repository.

## Stack

- **Back end:** Python 3.13, FastAPI, SQLAlchemy, bcrypt
- **Database:** PostgreSQL (Neon free tier) in production, SQLite for local runs
- **Front end:** plain HTML, CSS and JavaScript, no build step
- **AI:** Google Gemini 3.5 Flash through its OpenAI-compatible API (optional)
- **Hosting:** Render free web service, deployed from GitHub
- **CI:** GitHub Actions

## Run it locally

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
python seed_demo.py              # optional: creates the judge account
uvicorn app.main:app --reload
```

Open http://localhost:8000. Run the tests with `pytest`.

Environment variables (all optional locally):

| Name | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. Defaults to a local SQLite file. |
| `AI_API_KEY` | A Gemini API key from Google AI Studio. Turns on the AI helper. |
| `AI_MODEL` | Defaults to `gemini-3.5-flash`. |
| `AI_FALLBACK_MODEL` | Tried once when the main model is busy. Defaults to `gemini-2.5-flash`. |
| `AI_URL` | Any OpenAI-compatible chat endpoint. Defaults to Gemini's. |

## API

Interactive API docs are at `/api/docs` on the running app.

## Team

Team Glanris, ATF AI Challenge 2026/27, Ghana.

## Credits

The interface uses two open fonts, both under the SIL Open Font License 1.1 and self-hosted in
`app/static/fonts/` with their licences: [Bricolage Grotesque](https://github.com/ateliertriay/bricolage)
for headings and [Inter](https://github.com/rsms/inter) for text.

## License

MIT
