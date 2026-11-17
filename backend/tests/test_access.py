"""Optional shared-password gate."""

from app.config import Settings
from tests.test_api import error_code

PASSWORD = "correct horse battery staple"
GATED = "/api/tools"


def gated_client(make_client, settings, password=PASSWORD):
    data = settings.model_dump()
    data["access_password"] = password
    return make_client(custom_settings=Settings(_env_file=None, **data))[0]


def test_gate_is_off_by_default(make_client):
    client, _ = make_client()
    assert client.get(GATED).status_code == 200
    assert client.get("/api/health").json()["access_required"] is False


def test_missing_and_wrong_password_rejected(make_client, settings):
    client = gated_client(make_client, settings)
    missing = client.get(GATED)
    assert missing.status_code == 401 and error_code(missing) == "unauthorized"
    wrong = client.get(GATED, headers={"X-Access-Password": "nope"})
    assert wrong.status_code == 401 and error_code(wrong) == "unauthorized"
    assert PASSWORD not in wrong.text


def test_correct_password_allows_every_method(make_client, settings):
    client = gated_client(make_client, settings)
    headers = {"X-Access-Password": PASSWORD}
    assert client.get(GATED, headers=headers).status_code == 200
    created = client.post("/api/memories", json={"content": "I prefer metric units"}, headers=headers)
    assert created.status_code == 201
    assert client.get("/api/memories").status_code == 401  # still gated without the header


def test_health_stays_public_and_reports_requirement(make_client, settings):
    client = gated_client(make_client, settings)
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["access_required"] is True
    assert PASSWORD not in str(body)


def test_cors_preflight_and_error_responses_work_for_the_browser(make_client, settings):
    client = gated_client(make_client, settings)
    origin = {"Origin": "http://localhost:5173"}
    pre = client.options(
        GATED,
        headers={**origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-access-password"},
    )
    assert pre.status_code == 200
    assert "x-access-password" in pre.headers["access-control-allow-headers"].lower()
    denied = client.get(GATED, headers=origin)  # 401 must still carry CORS headers or the browser hides it
    assert denied.status_code == 401
    assert denied.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_repeated_wrong_passwords_are_rate_limited(make_client, settings):
    client = gated_client(make_client, settings)
    for _ in range(10):
        assert client.get(GATED, headers={"X-Access-Password": "guess"}).status_code == 401
    blocked = client.get(GATED, headers={"X-Access-Password": PASSWORD})
    assert blocked.status_code == 429 and error_code(blocked) == "rate_limited"


def test_rate_limit_is_per_client_and_resets_after_success(make_client, settings):
    client = gated_client(make_client, settings)
    for _ in range(5):
        client.get(GATED, headers={"X-Access-Password": "guess"})
    assert client.get(GATED, headers={"X-Access-Password": PASSWORD}).status_code == 200
    for _ in range(9):  # counter was cleared by the success, so 9 more failures are still allowed
        assert client.get(GATED, headers={"X-Access-Password": "guess"}).status_code == 401
    # a different client address (as appended by the proxy) is unaffected
    other = client.get(GATED, headers={"X-Access-Password": PASSWORD, "X-Forwarded-For": "1.2.3.4, 9.9.9.9"})
    assert other.status_code == 200


def test_spoofed_leading_forwarded_for_does_not_bypass_limit(make_client, settings):
    client = gated_client(make_client, settings)
    for i in range(10):
        client.get(GATED, headers={"X-Access-Password": "guess", "X-Forwarded-For": f"10.0.0.{i}, 9.9.9.9"})
    blocked = client.get(GATED, headers={"X-Access-Password": PASSWORD, "X-Forwarded-For": "10.0.0.99, 9.9.9.9"})
    assert blocked.status_code == 429
