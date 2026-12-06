import base64
import hashlib
import pytest
from lichess_study_creator.oauth import make_pkce, validate_callback
from lichess_study_creator.lichess import ApiError


def test_pkce_uses_s256_and_fresh_state():
    verifier, challenge, state = make_pkce()
    assert len(verifier) >= 43
    assert challenge == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert state != make_pkce()[2]


def test_callback_validates_state_and_path():
    assert validate_callback("/callback?state=expected&code=sample", "expected") == "sample"
    for path in ["/callback?state=wrong&code=sample", "/elsewhere?state=expected&code=sample", "/callback?state=expected&state=expected&code=sample", "/callback?state=expected"]:
        with pytest.raises(ValueError):
            validate_callback(path, "expected")
    with pytest.raises(ApiError, match="declined"):
        validate_callback("/callback?state=expected&error=access_denied", "expected")
