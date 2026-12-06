import httpx
import pytest
from lichess_study_creator.lichess import Lichess, ApiError, Uncertain, RateLimited


def client(handler):
    return Lichess("synthetic-test-value", transport=httpx.MockTransport(handler), interval=0)


@pytest.mark.parametrize("visibility", ["private", "public", "unlisted", None])
def test_study_details_do_not_require_or_enforce_visibility(visibility):
    study = {"id": "study001", "name": "Test", "ownerId": "tester", "chapters": [{"id": "chap0001", "name": "Test"}]}
    if visibility is not None:
        study["visibility"] = visibility
    api = client(lambda request: httpx.Response(200, json={"study": study}))
    assert api.study_details("study001").chapters == study["chapters"]


def test_unusable_chapter_ids_are_rejected():
    api = client(lambda request: httpx.Response(200, json={"study": {"id": "study001", "name": "Test", "ownerId": "tester", "chapters": [{"id": "bad"}]}}))
    with pytest.raises(ApiError):
        api.study_details("study001")


def test_create_explicitly_private_and_all_required_settings():
    def handler(request):
        body = request.content.decode()
        for field in ["visibility=private", "computer=owner", "explorer=owner", "cloneable=owner", "shareable=owner", "chat=owner"]:
            assert field in body
        return httpx.Response(200, json={"id": "study001"})
    assert client(handler).create("Test study") == "study001"


@pytest.mark.parametrize("body", [{"chapters": [], "error": None}, {"chapters": [{"id": "chap0001"}], "error": "partial"}, {"ok": True}])
def test_http_success_with_partial_or_missing_chapter_is_uncertain(body):
    api = client(lambda request: httpx.Response(200, json=body))
    with pytest.raises(Uncertain):
        api.upload("study001", "1. e4 *", "Test")


def test_post_timeout_is_not_retried():
    calls = []
    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("Synthetic timeout")
    with pytest.raises(Uncertain):
        client(handler).upload("study001", "1. e4 *", "Test")
    assert len(calls) == 1


def test_rate_limit_cooldown_blocks_more_requests():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(429)
    api = client(handler)
    for _ in range(2):
        with pytest.raises(RateLimited):
            api.account()
    assert len(calls) == 1
