from app.routes import create_app


def test_low_risk_event_allowed(tmp_path):
    app = create_app(tmp_path / "test.db")
    client = app.test_client()

    client.post(
        "/customers",
        json={
            "account_number": "ACC-100",
            "home_country": "CA",
            "usual_channel": "online",
            "account_age_days": 400,
            "segment": "standard",
        },
    )

    res = client.post(
        "/events/score",
        json={
            "event_id": "EVT-1",
            "account_number": "ACC-100",
            "amount": 120.0,
            "country": "CA",
            "channel": "online",
        },
    )
    assert res.status_code == 201
    body = res.get_json()
    assert body["decision"] == "ALLOW"
    assert body["risk_score"] == 0
    assert body["alert_created"] is False


def test_high_risk_event_creates_alert_and_triages(tmp_path):
    app = create_app(tmp_path / "test.db")
    client = app.test_client()

    client.post(
        "/customers",
        json={
            "account_number": "ACC-200",
            "home_country": "CA",
            "usual_channel": "mobile",
            "account_age_days": 10,
            "segment": "high_risk",
        },
    )

    res = client.post(
        "/events/score",
        json={
            "event_id": "EVT-2",
            "account_number": "ACC-200",
            "amount": 12500.0,
            "country": "US",
            "channel": "web",
        },
    )
    assert res.status_code == 201
    body = res.get_json()
    assert body["decision"] == "BLOCK"
    assert body["risk_score"] >= 70
    assert body["alert_created"] is True

    alert_id = body["alert_id"]
    triage_res = client.patch(
        f"/alerts/{alert_id}/triage",
        json={
            "disposition": "CONFIRMED_FRAUD",
            "analyst_note": "Foreign high-value transfer on new high-risk profile",
        },
    )
    assert triage_res.status_code == 200
    triaged = triage_res.get_json()
    assert triaged["status"] == "RESOLVED"
    assert triaged["disposition"] == "CONFIRMED_FRAUD"


def test_duplicate_event_is_idempotent(tmp_path):
    app = create_app(tmp_path / "test.db")
    client = app.test_client()

    payload = {
        "event_id": "EVT-DUP",
        "account_number": "ACC-300",
        "amount": 500.0,
        "country": "CA",
        "channel": "online",
    }
    first = client.post("/events/score", json=payload)
    second = client.post("/events/score", json=payload)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.get_json()["duplicate"] is True