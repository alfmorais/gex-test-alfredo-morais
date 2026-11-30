import pytest

from src.views.schemas.phone import normalize_phone_e164


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("+1 (237) 459-4862 ext. 5", ("+12374594862", True)),
        ("+16248333008", ("+16248333008", True)),
        ("8005551234", ("+18005551234", True)),
        ("18005551234", ("+18005551234", True)),
        ("12345", (None, False)),
        ("", (None, False)),
        (None, (None, False)),
        ("+44 20 7946 0958", ("+442079460958", True)),
    ],
)
def test_normalize_phone_e164(raw, expected):
    assert normalize_phone_e164(raw) == expected
