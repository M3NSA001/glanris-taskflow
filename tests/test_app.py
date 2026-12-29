from fastapi.testclient import TestClient

from app.main import app, parse_steps
from tests.conftest import HEADERS, make_client


def test_signup_creates_starter_list_and_logs_in(client):
    assert client.get("/api/me").json()["email"] == "ama@example.com"
    lists = client.get("/api/lists").json()
    assert len(lists) == 1 and lists[0]["open"] == 3


def test_signup_rejects_duplicate_and_bad_input(client):
    c = TestClient(app, headers=HEADERS)
    assert c.post("/api/auth/signup", json={"name": "X", "email": "AMA@example.com",
                                             "password": "secret123"}).status_code == 409
    assert c.post("/api/auth/signup", json={"name": "X", "email": "not-an-email",
                                             "password": "secret123"}).status_code == 422
    assert c.post("/api/auth/signup", json={"name": "X", "email": "x@example.com",
                                             "password": "short"}).status_code == 422
    assert c.post("/api/auth/signup", json={"name": "   ", "email": "y@example.com",
                                             "password": "secret123"}).status_code == 422


def test_login_logout_and_wrong_password(client):
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "ama@example.com",
                                                "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ama@example.com",
                                                "password": "secret123"}).status_code == 200
    assert client.get("/api/me").status_code == 200


def test_login_rate_limit(client):
    c = TestClient(app, headers=HEADERS)
    for _ in range(5):
        c.post("/api/auth/login", json={"email": "ama@example.com", "password": "nope"})
    r = c.post("/api/auth/login", json={"email": "ama@example.com", "password": "secret123"})
    assert r.status_code == 429


def test_signed_out_visitor_sees_no_data():
    c = TestClient(app, headers=HEADERS)
    assert c.get("/api/lists").status_code == 401
    assert c.get("/api/lists/1/items").status_code == 401


def test_requests_without_csrf_header_are_refused(client):
    raw = TestClient(app)
    raw.cookies = client.cookies
    assert raw.post("/api/lists", json={"name": "Sneaky"}).status_code == 403


def test_list_crud(client):
    lst = client.post("/api/lists", json={"name": "Groceries"}).json()
    assert client.patch(f"/api/lists/{lst['id']}", json={"name": "Market"}).json()["name"] == "Market"
    assert client.delete(f"/api/lists/{lst['id']}").status_code == 200
    assert all(x["id"] != lst["id"] for x in client.get("/api/lists").json())


def test_item_lifecycle_and_done_at_bottom(client):
    lst = client.post("/api/lists", json={"name": "Lab"}).json()
    a = client.post(f"/api/lists/{lst['id']}/items", json={"text": "Weigh nickel nitrate"}).json()
    b = client.post(f"/api/lists/{lst['id']}/items",
                    json={"text": "Calcine at 500 C", "due_date": "2027-02-20", "priority": 2}).json()
    client.patch(f"/api/items/{a['id']}", json={"done": True})
    items = client.get(f"/api/lists/{lst['id']}/items").json()
    assert [i["id"] for i in items] == [b["id"], a["id"]]
    assert items[1]["done"] and items[1]["completed_at"]
    client.patch(f"/api/items/{a['id']}", json={"done": False, "text": "Weigh 2.9 g nickel nitrate"})
    client.patch(f"/api/items/{b['id']}", json={"clear_due_date": True})
    items = {i["id"]: i for i in client.get(f"/api/lists/{lst['id']}/items").json()}
    assert not items[a["id"]]["done"] and items[a["id"]]["text"].startswith("Weigh 2.9")
    assert items[b["id"]]["due_date"] is None
    assert client.get("/api/lists").json()[-1]["open"] == 2
    client.delete(f"/api/items/{a['id']}")
    assert len(client.get(f"/api/lists/{lst['id']}/items").json()) == 1


def test_empty_item_rejected(client):
    lst = client.get("/api/lists").json()[0]
    assert client.post(f"/api/lists/{lst['id']}/items", json={"text": "   "}).status_code == 422


def test_reorder_and_clear_completed(client):
    lst = client.post("/api/lists", json={"name": "Order"}).json()
    ids = [client.post(f"/api/lists/{lst['id']}/items", json={"text": t}).json()["id"] for t in "abc"]
    client.put(f"/api/lists/{lst['id']}/items/order", json={"ids": ids[::-1]})
    assert [i["id"] for i in client.get(f"/api/lists/{lst['id']}/items").json()] == ids[::-1]
    client.patch(f"/api/items/{ids[0]}", json={"done": True})
    assert client.post(f"/api/lists/{lst['id']}/clear-completed").json()["removed"] == 1


def test_users_cannot_touch_each_others_data(client):
    lst = client.get("/api/lists").json()[0]
    item = client.get(f"/api/lists/{lst['id']}/items").json()[0]
    kofi = make_client("Kofi", "kofi@example.com")
    assert len(kofi.get("/api/lists").json()) == 1  # only his own starter list
    assert kofi.get(f"/api/lists/{lst['id']}/items").status_code == 404
    assert kofi.patch(f"/api/lists/{lst['id']}", json={"name": "Mine"}).status_code == 404
    assert kofi.delete(f"/api/lists/{lst['id']}").status_code == 404
    assert kofi.post(f"/api/lists/{lst['id']}/items", json={"text": "x"}).status_code == 404
    assert kofi.patch(f"/api/items/{item['id']}", json={"done": True}).status_code == 404
    assert kofi.delete(f"/api/items/{item['id']}").status_code == 404
    assert kofi.get(f"/api/lists/{lst['id']}/export.csv").status_code == 404
    assert kofi.get("/api/search", params={"q": "Tick"}).json()[0]["list_id"] != lst["id"]


def test_sharing(client):
    lst = client.post("/api/lists", json={"name": "Team Glanris"}).json()
    kofi = make_client("Kofi", "kofi@example.com")
    assert client.post(f"/api/lists/{lst['id']}/shares", json={"email": "nobody@example.com"}).status_code == 404
    assert client.post(f"/api/lists/{lst['id']}/shares", json={"email": "KOFI@example.com"}).status_code == 201
    shared = [x for x in kofi.get("/api/lists").json() if x["id"] == lst["id"]][0]
    assert shared["role"] == "editor"
    new = kofi.post(f"/api/lists/{lst['id']}/items", json={"text": "Write README"})
    assert new.status_code == 201
    # an editor can't rename, delete or reshare the owner's list
    assert kofi.patch(f"/api/lists/{lst['id']}", json={"name": "x"}).status_code == 404
    assert kofi.delete(f"/api/lists/{lst['id']}").status_code == 404
    # the member can leave
    kofi_id = kofi.get("/api/me").json()["id"]
    assert kofi.delete(f"/api/lists/{lst['id']}/shares/{kofi_id}").status_code == 200
    assert kofi.get(f"/api/lists/{lst['id']}/items").status_code == 404


def test_search_and_export(client):
    lst = client.get("/api/lists").json()[0]
    assert len(client.get("/api/search", params={"q": "drag"}).json()) == 1
    r = client.get(f"/api/lists/{lst['id']}/export.csv")
    assert r.status_code == 200 and "item,done" in r.text


def test_change_password_and_delete_account(client):
    assert client.post("/api/me/password", json={"current_password": "bad",
                                                 "new_password": "newsecret1"}).status_code == 400
    assert client.post("/api/me/password", json={"current_password": "secret123",
                                                 "new_password": "newsecret1"}).status_code == 200
    assert client.request("DELETE", "/api/me", json={"password": "newsecret1"}).status_code == 200
    c = TestClient(app, headers=HEADERS)
    assert c.post("/api/auth/login", json={"email": "ama@example.com",
                                           "password": "newsecret1"}).status_code == 401


def test_ai_off_without_key(client):
    assert client.get("/api/config").json() == {"ai_enabled": False}
    item = client.get(f"/api/lists/{client.get('/api/lists').json()[0]['id']}/items").json()[0]
    assert client.post(f"/api/items/{item['id']}/breakdown").status_code == 503


def test_parse_steps_handles_messy_replies():
    assert parse_steps('Sure! ["Buy flour", "Mix dough"]') == ["Buy flour", "Mix dough"]
    assert parse_steps("1. Buy flour\n2) Mix dough\n- Bake") == ["Buy flour", "Mix dough", "Bake"]


def test_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_ai_breakdown_inserts_steps_after_item(client, monkeypatch):
    import app.main as m

    class FakeResp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '["Book the lab", "Weigh reagents", "Run test"]'}}]}

    monkeypatch.setattr(m, "AI_API_KEY", "test-key")
    monkeypatch.setattr(m.httpx, "post", lambda *a, **k: FakeResp())
    lst = client.post("/api/lists", json={"name": "AI"}).json()
    first = client.post(f"/api/lists/{lst['id']}/items", json={"text": "Run experiment"}).json()
    last = client.post(f"/api/lists/{lst['id']}/items", json={"text": "Write report"}).json()
    steps = client.post(f"/api/items/{first['id']}/breakdown").json()
    assert [s["text"] for s in steps] == ["Book the lab", "Weigh reagents", "Run test"]
    texts = [i["text"] for i in client.get(f"/api/lists/{lst['id']}/items").json()]
    assert texts == ["Run experiment", "Book the lab", "Weigh reagents", "Run test", "Write report"]
    assert last["id"]


def test_ai_request_body_uses_low_reasoning_for_thinking_models(monkeypatch):
    import app.main as m
    for model in ("gemini-3.5-flash", "openai/gpt-oss-20b"):
        monkeypatch.setattr(m, "AI_MODEL", model)
        assert m.ai_request_body("x")["reasoning_effort"] == "low"
    monkeypatch.setattr(m, "AI_MODEL", "llama-3.3-70b-versatile")
    assert "reasoning_effort" not in m.ai_request_body("x")


def test_ai_breakdown_retries_plainly_after_400(client, monkeypatch):
    import app.main as m

    class Resp:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, "bad request"

        def raise_for_status(self):
            if self.status_code >= 400:
                raise m.httpx.HTTPStatusError("bad", request=None, response=self)

        def json(self):
            return self._body

    calls = []

    def fake_post(url, **kw):
        calls.append(kw["json"])
        if len(calls) == 1:
            return Resp(400, {})
        return Resp(200, {"choices": [{"message": {"content": '["Step one", "Step two", "Step three"]'}}]})

    monkeypatch.setattr(m, "AI_API_KEY", "test-key")
    monkeypatch.setattr(m.httpx, "post", fake_post)
    lst = client.post("/api/lists", json={"name": "AI"}).json()
    item = client.post(f"/api/lists/{lst['id']}/items", json={"text": "Plan trip"}).json()
    steps = client.post(f"/api/items/{item['id']}/breakdown").json()
    assert [s["text"] for s in steps] == ["Step one", "Step two", "Step three"]
    assert len(calls) == 2 and set(calls[1]) == {"model", "messages"}


def test_ai_breakdown_uses_backup_model_when_busy(client, monkeypatch):
    import app.main as m

    class Resp:
        def __init__(self, code, body):
            self.status_code, self._body, self.text = code, body, "busy"

        def raise_for_status(self):
            if self.status_code >= 400:
                raise m.httpx.HTTPStatusError("busy", request=None, response=self)

        def json(self):
            return self._body

    models = []

    def fake_post(url, **kw):
        models.append(kw["json"]["model"])
        if len(models) == 1:
            return Resp(503, {})
        return Resp(200, {"choices": [{"message": {"content": '["A", "B", "C"]'}}]})

    monkeypatch.setattr(m, "AI_API_KEY", "test-key")
    monkeypatch.setattr(m, "AI_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setattr(m, "AI_FALLBACK_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(m.httpx, "post", fake_post)
    lst = client.post("/api/lists", json={"name": "AI"}).json()
    item = client.post(f"/api/lists/{lst['id']}/items", json={"text": "Plan trip"}).json()
    steps = client.post(f"/api/items/{item['id']}/breakdown").json()
    assert [s["text"] for s in steps] == ["A", "B", "C"]
    assert models == ["gemini-3.1-flash-lite", "gemini-2.5-flash"]
