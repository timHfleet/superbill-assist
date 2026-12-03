import re

import pytest

import app as app_module

PASSWORD = "copper lantern river 42"


@pytest.fixture(autouse=True)
def fresh_database(tmp_path, monkeypatch):
    """Every test gets its own empty database and fresh rate limits."""
    monkeypatch.setenv("SUPERBILL_DB", str(tmp_path / "test.db"))
    app_module.app.config.update(TESTING=True, DATABASE=str(tmp_path / "test.db"))
    app_module.limiter.reset()
    app_module.auth_limiter.reset()
    yield


def csrf(client, path="/login"):
    return re.search(r"name='csrf' value='([^']+)'", client.get(path).get_data(as_text=True)).group(1)


def register(client, email="coder@example.com", name="Casey Coder", password=PASSWORD):
    return client.post("/register", data={"csrf": csrf(client, "/register"), "name": name, "email": email,
                                          "password": password, "confirm": password})


@pytest.fixture()
def anon():
    return app_module.app.test_client()


@pytest.fixture()
def client():
    """A signed-in client whose JSON requests carry the anti-forgery token automatically."""
    c = app_module.app.test_client()
    assert register(c).status_code == 302
    token = re.search(r"name='csrf-token' content='([^']+)'", c.get("/app").get_data(as_text=True)).group(1)
    c.environ_base["HTTP_X_CSRF_TOKEN"] = token
    return c
