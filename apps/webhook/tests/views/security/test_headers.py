from src.views.security.headers import filter_persisted_headers


def test_drops_credentials():
    result = filter_persisted_headers({
        "Authorization": "Bearer x",
        "Cookie": "a=b",
        "Content-Type": "application/json",
        "X-Correlation-ID": "abc",
    })

    assert "authorization" not in result
    assert "cookie" not in result
    assert result["content-type"] == "application/json"
    assert result["x-correlation-id"] == "abc"


def test_drops_unlisted_headers():
    result = filter_persisted_headers({
        "Authorization": "Bearer x",
        "X-Api-Key": "secret",
        "X-Forwarded-For": "203.0.113.10",
        "X-Real-IP": "203.0.113.10",
        "X-Signature": "deadbeef",
    })

    assert result == {}


def test_keeps_all_allowlisted_headers_with_lowercase_keys():
    result = filter_persisted_headers({
        "Content-Type": "application/json",
        "Content-Length": "42",
        "User-Agent": "gateway/1.0",
        "X-GR-Encrypted": "true",
        "X-Correlation-ID": "abc",
    })

    assert result == {
        "content-type": "application/json",
        "content-length": "42",
        "user-agent": "gateway/1.0",
        "x-gr-encrypted": "true",
        "x-correlation-id": "abc",
    }
