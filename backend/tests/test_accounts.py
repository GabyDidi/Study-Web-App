"""Tests for student accounts, saved items, and posts tied to accounts."""
import pytest

from .conftest import make_client

SIGNUP = {"email": "Gabby.D@mtu.edu.ng", "matric": "21/0101", "displayName": "Gabby D",
          "password": "jollof at seven"}


@pytest.fixture
def ac(tmp_path):
    # Fewer hashing rounds so the tests run fast; the real server uses 390,000.
    with make_client(tmp_path, password_iterations=1000, max_failed_logins=3, login_lock_seconds=60) as c:
        yield c


def signup(c, **changes):
    return c.post("/api/auth/signup", json={**SIGNUP, **changes})


# ---------- sign up ----------
def test_signup_logs_you_in_and_hides_the_hash(ac):
    r = signup(ac)
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "gabby.d@mtu.edu.ng" and body["matric"] == "21/0101" and body["displayName"] == "Gabby D"
    assert "password" not in str(body).lower() and "hash" not in str(body).lower()
    cookie = r.headers["set-cookie"].lower()
    assert "hub_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert ac.get("/api/me").json()["displayName"] == "Gabby D"


@pytest.mark.parametrize("change, message", [
    ({"email": "gabby@gmail.com"}, "MTU school email"),
    ({"email": "not-an-email"}, "does not look right"),
    ({"matric": "!!"}, "matric number"),
    ({"displayName": "Admin"}, "reserved"),
    ({"displayName": "<b>x</b>"}, "Use only letters"),
    ({"password": "short"}, "at least 8"),
    ({"password": "12345678abc"}, "too easy"),
    ({"password": "my gabby.d pass"}, "email name"),
])
def test_signup_rejects_bad_details(ac, change, message):
    r = signup(ac, **change)
    assert r.status_code == 422 and message in r.json()["detail"]


def test_subdomain_email_allowed(ac):
    assert signup(ac, email="x@student.mtu.edu.ng").status_code == 201


def test_duplicates_rejected(ac):
    assert signup(ac).status_code == 201
    ac.cookies.clear()
    assert signup(ac, matric="22/0202", displayName="Other").status_code == 409             # same email
    assert signup(ac, email="b@mtu.edu.ng", displayName="Other").status_code == 409         # same matric
    r = signup(ac, email="b@mtu.edu.ng", matric="22/0202", displayName="gabby d")            # same name, any case
    assert r.status_code == 409 and "display name" in r.json()["detail"]


# ---------- log in / out ----------
def test_login_with_email_or_matric_and_logout(ac):
    signup(ac)
    ac.post("/api/auth/logout")
    assert ac.get("/api/me").status_code == 401
    assert ac.post("/api/auth/login", json={"identifier": "GABBY.D@mtu.edu.ng", "password": "jollof at seven"}).status_code == 200
    ac.post("/api/auth/logout")
    assert ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "jollof at seven"}).status_code == 200
    assert ac.get("/api/me").status_code == 200


def test_wrong_password_and_unknown_user_give_same_message(ac):
    signup(ac)
    ac.cookies.clear()
    a = ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "wrong password"})
    b = ac.post("/api/auth/login", json={"identifier": "nobody@mtu.edu.ng", "password": "wrong password"})
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"]


def test_lockout_after_too_many_wrong_passwords(ac):
    signup(ac)
    ac.cookies.clear()
    for _ in range(3):
        ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "wrong password"})
    r = ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "jollof at seven"})
    assert r.status_code == 429 and "wait" in r.json()["detail"]


def test_logout_really_ends_the_session(ac):
    signup(ac)
    token = ac.cookies.get("hub_session")
    ac.post("/api/auth/logout")
    ac.cookies.set("hub_session", token)          # replaying the old cookie must not work
    assert ac.get("/api/me").status_code == 401


def test_fake_cookie_is_ignored(ac):
    ac.cookies.set("hub_session", "made-up-token")
    assert ac.get("/api/me").status_code == 401


# ---------- profile ----------
def test_change_name_and_password(ac, tmp_path):
    signup(ac)
    assert ac.put("/api/me/name", json={"displayName": "Gabby Didi"}).json()["displayName"] == "Gabby Didi"
    assert ac.post("/api/me/password", json={"current": "wrong one", "new": "a brand new phrase"}).status_code == 403
    assert ac.post("/api/me/password", json={"current": "jollof at seven", "new": "a brand new phrase"}).status_code == 204
    ac.post("/api/auth/logout")
    assert ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "a brand new phrase"}).status_code == 200


def test_password_change_logs_out_other_devices(ac):
    signup(ac)
    old_device = ac.cookies.get("hub_session")
    ac.post("/api/auth/logout")
    ac.post("/api/auth/login", json={"identifier": "21/0101", "password": "jollof at seven"})
    ac.post("/api/me/password", json={"current": "jollof at seven", "new": "a brand new phrase"})
    assert ac.get("/api/me").status_code == 200            # this device stays logged in
    ac.cookies.set("hub_session", old_device)
    assert ac.get("/api/me").status_code == 401


def test_delete_account(ac):
    signup(ac)
    ac.put("/api/me/saved", json={"kind": "pq", "id": "1", "title": "ACC 101"})
    assert ac.post("/api/me/delete", json={"password": "wrong one"}).status_code == 403
    assert ac.post("/api/me/delete", json={"password": "jollof at seven"}).status_code == 204
    assert ac.get("/api/me").status_code == 401
    assert signup(ac).status_code == 201                    # email is free again
    assert ac.get("/api/me/saved").json()["items"] == []    # old saved items are gone


# ---------- saved items ----------
def test_saved_items_need_login(ac):
    assert ac.get("/api/me/saved").status_code == 401
    assert ac.put("/api/me/saved", json={"kind": "pq", "id": "1", "title": "x"}).status_code == 401


def test_save_list_filter_remove(ac):
    signup(ac)
    ac.put("/api/me/saved", json={"kind": "pq", "id": "3", "title": "ACC 101 Principles", "subtitle": "100 Level"})
    ac.put("/api/me/saved", json={"kind": "course", "id": "https://ocw.mit.edu/x/y", "title": "MIT course",
                                  "url": "https://ocw.mit.edu/x/y"})
    ac.put("/api/me/saved", json={"kind": "pq", "id": "3", "title": "ACC 101 Principles"})   # twice = once
    items = ac.get("/api/me/saved").json()["items"]
    assert len(items) == 2
    assert [i["kind"] for i in ac.get("/api/me/saved?kind=course").json()["items"]] == ["course"]
    r = ac.delete("/api/me/saved", params={"kind": "course", "id": "https://ocw.mit.edu/x/y"})
    assert r.status_code == 204
    assert len(ac.get("/api/me/saved").json()["items"]) == 1


def test_saved_url_must_be_safe(ac):
    signup(ac)
    item = ac.put("/api/me/saved", json={"kind": "site", "id": "evil", "title": "x", "url": "javascript:alert(1)"}).json()
    assert item["url"] == ""
    ok = ac.put("/api/me/saved", json={"kind": "post", "id": "4", "title": "y", "url": "discussion.html#post-4"}).json()
    assert ok["url"] == "discussion.html#post-4"


def test_students_cannot_see_each_others_saved_items(ac):
    signup(ac)
    ac.put("/api/me/saved", json={"kind": "pq", "id": "1", "title": "Mine"})
    ac.post("/api/auth/logout")
    signup(ac, email="b@mtu.edu.ng", matric="22/0202", displayName="Bisi")
    assert ac.get("/api/me/saved").json()["items"] == []


def test_bad_kind_rejected(ac):
    signup(ac)
    assert ac.put("/api/me/saved", json={"kind": "virus", "id": "1", "title": "x"}).status_code == 422


# ---------- posts tied to accounts ----------
POST = {"cat": "general", "title": "Who has CSC 201?", "body": "Looking for 2023 papers."}


def test_logged_in_post_uses_display_name_whatever_is_typed(ac):
    signup(ac)
    p = ac.post("/api/posts", json={**POST, "author": "Someone Else"}).json()
    assert p["author"] == "Gabby D"
    r = ac.post(f"/api/posts/{p['id']}/replies", json={"body": "Me too", "author": "Fake"}).json()
    assert r["author"] == "Gabby D"


def test_visitors_cannot_post_as_a_registered_student(ac):
    signup(ac)
    ac.post("/api/auth/logout")
    r = ac.post("/api/posts", json={**POST, "author": "gabby d"})
    assert r.status_code == 409
    assert ac.post("/api/posts", json={**POST, "author": ""}).json()["author"] == "Anonymous"
    assert ac.post("/api/posts", json={**POST, "author": "Tunde"}).json()["author"] == "Tunde"


def test_rate_limit_counts_per_account_not_per_ip(tmp_path):
    with make_client(tmp_path, password_iterations=1000) as c:
        c.app.state.settings.rate_limit_writes_per_min = 2
        signup(c)
        assert c.post("/api/posts", json=POST).status_code == 201
        assert c.post("/api/posts", json=POST).status_code == 201
        assert c.post("/api/posts", json=POST).status_code == 429      # this account is over its limit
        c.post("/api/auth/logout")
        signup(c, email="b@mtu.edu.ng", matric="22/0202", displayName="Bisi")
        assert c.post("/api/posts", json=POST).status_code == 201      # same IP, different student: fine


def test_status_says_who_is_logged_in_without_an_error(ac):
    assert ac.get("/api/auth/status").json() == {"user": None}
    signup(ac)
    assert ac.get("/api/auth/status").json()["user"]["displayName"] == "Gabby D"
