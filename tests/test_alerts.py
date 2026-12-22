from rideflow import alerts
from rideflow.alerts import Alert


def test_slack_message_is_capped_and_ordered():
    many = [Alert(str(i), "warning", f"t{i}", "d") for i in range(30)]
    payload = alerts.slack_payload(many)
    assert len(payload["blocks"]) == 22
    assert "10 more" in payload["blocks"][-1]["elements"][0]["text"]


def test_email_escapes_html():
    message = alerts.email_message([Alert("k", "critical", "<b>x</b>", "a & b")])
    assert message["Subject"] == "[Data pipeline] 1 critical, 0 warning"
    body = message.get_body(("html",)).get_content()
    assert "&lt;b&gt;x&lt;/b&gt;" in body and "a &amp; b" in body


def test_slack_delivery(settings, monkeypatch):
    calls = []

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/x")
    monkeypatch.setattr(alerts.requests, "post", lambda url, **kw: calls.append((url, kw)) or Ok())
    assert alerts.deliver([Alert("k", "critical", "t", "d")], settings) == ["slack"]
    assert calls[0][0] == "https://hooks.example/x"
