"""First start, login, logout and password reset."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from app import reset_password
from app.core import db, security, users
from app.core.config import load_config
from app.main import create_app

ADMIN = {"name": "Анна", "password": "correct horse"}
SETUP = ADMIN | {"repeat": ADMIN["password"]}


def test_first_start_leads_to_empty_session_list(client: TestClient) -> None:
    assert client.get("/").url.path == "/setup"
    assert client.post("/setup", data=SETUP | {"repeat": "typo"}).status_code == 400

    page = client.post("/setup", data=SETUP)

    assert page.url.path == "/"
    assert "Пока нет ни одной игры" in page.text


def test_setup_is_closed_once_a_user_exists(client: TestClient) -> None:
    client.post("/setup", data=SETUP)
    stranger = TestClient(client.app)

    assert stranger.get("/setup").url.path == "/login"
    assert stranger.post("/setup", data=SETUP | {"name": "Чужой"}).url.path == "/login"
    assert stranger.get("/").url.path == "/login"


def test_simultaneous_setup_creates_one_admin() -> None:
    path = load_config().db_path
    db.init_db(path)

    def create(name: str) -> bool:
        with db.connect(path) as conn:
            return users.create_first_admin(conn, name, "correct horse")

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(create, "abcd"))

    assert results.count(True) == 1


def test_login_and_logout(client: TestClient) -> None:
    client.post("/setup", data=SETUP)
    assert client.post("/logout").url.path == "/login"
    assert client.get("/").url.path == "/login"

    assert client.post("/login", data=ADMIN | {"password": "wrong"}).status_code == 401
    answer = client.post("/login", data=ADMIN, follow_redirects=False)

    cookie = answer.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=2592000" in cookie
    assert client.get("/").url.path == "/"


def test_changed_secret_ends_logins_but_app_starts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/setup", data=SETUP)
    monkeypatch.setenv("BUNKER_SECRET_KEY", "a new secret")
    restarted = TestClient(create_app(), cookies=client.cookies)

    assert restarted.get("/").url.path == "/login"
    assert restarted.post("/login", data=ADMIN).url.path == "/"


def test_password_reset_ends_old_logins(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/setup", data=SETUP)
    monkeypatch.setattr("sys.argv", ["reset_password", ADMIN["name"]])
    monkeypatch.setattr("getpass.getpass", lambda prompt: "battery staple")

    reset_password.main()

    assert client.get("/").url.path == "/login"
    assert client.post("/login", data=ADMIN).status_code == 401
    assert client.post("/login", data=ADMIN | {"password": "battery staple"}).url.path == "/"


def test_only_two_passwords_are_checked_at_a_time(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/setup", data=SETUP)
    client.post("/logout")
    check = users.verify_password
    entered, go_on = [Event(), Event()], Event()
    waiting = iter(entered)

    def slow_check(password: str, stored: str) -> bool:
        next(waiting).set()
        assert go_on.wait(10)
        return check(password, stored)

    monkeypatch.setattr(users, "verify_password", slow_check)
    with client, ThreadPoolExecutor(2) as pool:
        try:
            logins = [pool.submit(client.post, "/login", data=ADMIN) for _ in entered]
            assert all(event.wait(10) for event in entered)
            for path in ("/login", "/setup"):
                refused = client.post(path, data=SETUP)
                assert refused.status_code == 429 and "Слишком много входов" in refused.text
        finally:
            go_on.set()
        assert [login.result().url.path for login in logins] == ["/", "/"]

    monkeypatch.setattr(users, "verify_password", check)
    for _ in range(3):  # the places are free again, also after a wrong password
        assert client.post("/login", data=ADMIN | {"password": "wrong"}).status_code == 401
    assert client.post("/login", data=ADMIN).status_code == 200


def test_failed_login_hashes_for_any_name_and_logs_no_name(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client.post("/setup", data=SETUP)
    hashed = []
    scrypt = security._scrypt
    monkeypatch.setattr(security, "_scrypt", lambda *args: hashed.append(args[2:]) or scrypt(*args))

    for name in (ADMIN["name"], "my-secret-password"):
        client.post("/login", data={"name": name, "password": "wrong"})

    assert len(hashed) == 2 and hashed[0] == hashed[1]
    assert caplog.text.count("failed login from testclient") == 2
    assert ADMIN["name"] not in caplog.text and "my-secret-password" not in caplog.text


@pytest.mark.parametrize(
    "origin", ["http://evil.example", "http://testserver:9000", "null", "http://["]
)
def test_cross_site_requests_are_refused(client: TestClient, origin: str) -> None:
    assert client.post("/setup", data=SETUP, headers={"origin": origin}).status_code == 403
    assert client.get("/").url.path == "/setup"
