import pytest

from app import app, limiter


@pytest.fixture()
def client():
    app.config.update(TESTING=True)
    limiter.reset()
    return app.test_client()


def test_pages(client):
    site = client.get("/")
    assert site.status_code == 200 and b"Patient privacy and security come first" in site.data and b"Security you can check" in site.data
    assert b'href="/app"' in site.data          # "Try the app" points at the local workbench
    assert client.get("/app").status_code == 200


def test_visits(client):
    ids = [v["id"] for v in client.get("/api/visits").get_json()]
    assert set(ids) == {"strep", "ankle", "lac", "dm", "back"}


def test_analyze_and_answer(client):
    note = next(v["note"] for v in client.get("/api/visits").get_json() if v["id"] == "back")
    r = client.post("/api/analyze", json={"note": note})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    assert not r.get_json()["ready_for_coder"]
    r = client.post("/api/answer", json={"note": note, "alert_id": "sciatica-side"}).get_json()
    assert "down the left leg" in r["note"]
    assert "M54.42" in [c["code"] for c in r["analysis"]["codes"]]


def test_bad_input(client):
    assert client.post("/api/analyze", json={}).status_code == 400
    assert client.post("/api/analyze", data="not json").status_code == 415
    assert client.post("/api/analyze", json={"note": "x" * 20_001}).status_code == 413
    r = client.post("/api/answer", json={"note": "New patient with a cough.", "alert_id": "nope"})
    assert r.status_code == 400 and "error" in r.get_json()


def test_superbill_download(client):
    r = client.post("/api/superbill", json={"note": "Established patient with hypertension.", "label": "<b>9:00</b>"})
    assert r.status_code == 200 and r.mimetype == "text/plain"
    assert b"<b>" not in r.data and b"I10" in r.data


def test_video_page_and_audio(client):
    assert client.get("/video").status_code == 200
    r = client.get("/video-assets/vo1.wav")
    assert r.status_code == 200 and r.data[:4] == b"RIFF"
    assert client.get("/video-assets/../app.py").status_code == 404
