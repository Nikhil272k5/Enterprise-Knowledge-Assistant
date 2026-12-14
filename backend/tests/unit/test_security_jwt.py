import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    verify_password,
)

U, ORG = uuid.uuid4(), uuid.uuid4()


def test_password_hash_is_argon2_and_verifies():
    h = hash_password("Correct-Horse-9")
    assert h.startswith("$argon2id$")
    assert verify_password("Correct-Horse-9", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)  # unknown user path, constant-ish time


def test_access_token_roundtrip_has_expected_claims():
    t = create_access_token(user_id=U, organization_id=ORG, roles=["hr"])
    c = decode_access_token(t)
    assert c["sub"] == str(U) and c["org"] == str(ORG) and c["type"] == "access" and c["roles"] == ["hr"]


def test_expired_token_rejected():
    t = create_access_token(user_id=U, organization_id=ORG, roles=[], expires_minutes=-1)
    with pytest.raises(AuthenticationError):
        decode_access_token(t)


def test_tampered_and_wrong_key_tokens_rejected():
    t = create_access_token(user_id=U, organization_id=ORG, roles=[])
    with pytest.raises(AuthenticationError):
        decode_access_token(t[:-3] + ("AAA" if not t.endswith("AAA") else "BBB"))
    forged = jwt.encode(
        {"sub": str(U), "org": str(ORG), "type": "access", "exp": datetime.now(UTC) + timedelta(hours=1)},
        "another-key" * 5,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(forged)


def test_alg_none_and_wrong_type_rejected():
    s = get_settings()
    none_tok = jwt.encode(
        {"sub": str(U), "org": str(ORG), "type": "access", "exp": datetime.now(UTC) + timedelta(hours=1)},
        key=None,
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(none_tok)
    refresh_like = jwt.encode(
        {"sub": str(U), "org": str(ORG), "type": "refresh", "exp": datetime.now(UTC) + timedelta(hours=1)},
        s.jwt_secret_key,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(refresh_like)


def test_missing_required_claims_rejected():
    s = get_settings()
    t = jwt.encode({"sub": str(U), "exp": datetime.now(UTC) + timedelta(hours=1)}, s.jwt_secret_key, algorithm="HS256")
    with pytest.raises(AuthenticationError):
        decode_access_token(t)


def test_refresh_tokens_are_random_and_only_hash_is_stored():
    a, ha = new_refresh_token()
    b, hb = new_refresh_token()
    assert a != b and len(a) >= 48
    assert ha == hash_refresh_token(a) and ha != a and len(ha) == 64 and ha != hb


def test_production_requires_strong_secret(monkeypatch):
    from app.core.config import Settings

    with pytest.raises(ValueError):
        Settings(app_env="production", jwt_secret_key="")
    with pytest.raises(ValueError):
        Settings(app_env="production", jwt_secret_key="short")
    assert json.dumps(Settings(app_env="test").jwt_secret_key) != '""'  # ephemeral key generated
