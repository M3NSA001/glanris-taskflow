"""Create the judges' test account with a few sample lists.

Run once after deploying:  python seed_demo.py
Set DEMO_EMAIL and DEMO_PASSWORD first to choose the login (defaults below).
"""
import os
from datetime import date, timedelta

from app.auth import hash_password
from app.db import Item, SessionLocal, TodoList, User, init_db, utcnow

EMAIL = os.getenv("DEMO_EMAIL", "judge@glanris.app").lower()
PASSWORD = os.getenv("DEMO_PASSWORD", "Judge-2027")

init_db()
db = SessionLocal()
if db.query(User).filter_by(email=EMAIL).first():
    print("Demo account already exists:", EMAIL)
    raise SystemExit
user = User(name="ATF Judge", email=EMAIL, password_hash=hash_password(PASSWORD))
db.add(user)
db.commit()
today = date.today()
samples = {
    "Warmup checklist": [("Read the warmup brief", True, None, 1), ("Deploy the app", True, None, 2),
                         ("Record a 3-minute demo", False, today + timedelta(days=2), 2),
                         ("Submit the repo and live link", False, today + timedelta(days=4), 2)],
    "Groceries": [("Rice", False, None, 1), ("Plantain", False, None, 1), ("Tomatoes", True, None, 0),
                  ("Shito", False, today - timedelta(days=1), 1)],
}
for pos, (name, items) in enumerate(samples.items()):
    lst = TodoList(owner_id=user.id, name=name, position=pos)
    db.add(lst)
    db.commit()
    for ipos, (text, done, due, prio) in enumerate(items):
        db.add(Item(list_id=lst.id, text=text, done=done, due_date=due, priority=prio, position=ipos,
                    completed_at=utcnow() if done else None))
db.commit()
print("Created demo account:", EMAIL)
