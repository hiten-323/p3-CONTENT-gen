"""Tests for LinkedIn preflight validation (added 2026-12-28)."""
import io
import urllib.error

from engine_v2.publishers import Publisher


def test_linkedin_preflight_missing_env():
    pub = Publisher(env={})
    res = pub.preflight_linkedin(probe=False)
    assert res.ok is False
    assert "missing_env=" in res.detail


def test_linkedin_preflight_refreshes_on_401():
    calls = []

    def fake_get(url, params, headers):
        calls.append((url, headers["Authorization"]))
        if "v2/me" in url and headers["Authorization"] == "Bearer oldtok":
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b"{}"))
        return {"sub": "abc123"}

    def fake_form(url, payload, headers):
        return {"access_token": "newtok"}

    pub = Publisher(
        env={
            "LINKEDIN_ACCESS_TOKEN": "oldtok",
            "LI_AUTHOR_URN": "urn:li:person:abc123",
            "LI_REFRESH_TOKEN": "reftok",
            "LI_CLIENT_ID": "cid",
            "LI_CLIENT_SECRET": "csec",
        },
        get_transport=fake_get,
        form_transport=fake_form,
    )
    res = pub.preflight_linkedin(probe=True)
    assert res.ok is True
    assert "ok_refreshed" in res.detail
    assert pub.env["LINKEDIN_ACCESS_TOKEN"] == "newtok"


def test_linkedin_preflight_derives_bad_urn():
    pub = Publisher(
        env={"LINKEDIN_ACCESS_TOKEN": "tok", "LI_AUTHOR_URN": "bad_urn"},
        get_transport=lambda url, params, headers: {"id": "998877"} if "v2/me" in url else {},
    )
    res = pub.preflight_linkedin(probe=True)
    assert res.ok is True
    assert "urn:li:member:998877" in res.detail


def test_cli_preflight_no_probe(monkeypatch):
    from engine_v2 import cli
    monkeypatch.setenv("LINKEDIN_ACCESS_TOKEN", "tok")
    monkeypatch.setenv("LI_AUTHOR_URN", "urn:li:person:abc123")
    assert cli.main(["preflight", "--no-probe"]) == 0
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("LI_REFRESH_TOKEN", raising=False)
    assert cli.main(["preflight", "--no-probe"]) == 1
