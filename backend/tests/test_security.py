from datetime import UTC, datetime, timedelta
from secrets import token_hex

import jwt
import pytest

from app import security


@pytest.mark.parametrize("case", [
    "wrong_secret",
    "missing_subject",
    "missing_expiration",
])
def test_reject_invalid_jwt(case, monkeypatch):
    secret = token_hex(32)
    monkeypatch.setattr(security, "JWT_SECRET_KEY", secret)
    expires = datetime.now(UTC) + timedelta(minutes=60)
    payload = {"sub": "42", "exp": expires}

    if case == "wrong_secret":
        secret = token_hex(32)
    elif case == "missing_subject":
        del payload["sub"]
    elif case == "missing_expiration":
        del payload["exp"]

    token = jwt.encode(payload, secret, algorithm=security.JWT_ALGORITHM)
    result = security.verify_access_token(token)
    assert result is None
