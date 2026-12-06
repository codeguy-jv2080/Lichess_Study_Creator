import threading
import httpx
import pytest
from lichess_study_creator.diagnostics import describe_response, format_details
from lichess_study_creator.lichess import RequestCancelled
from test_request_pacing import simulated_client


def test_rejection_details_use_actual_response_without_extra_requests():
    calls, details = [], []
    cancel = threading.Event()
    api, clock = simulated_client(lambda request: calls.append(request) or httpx.Response(
        429, headers={"Retry-After": "95"}, json={"error": "Too many requests. Please try later."}))
    api.on_diagnostic = details.append
    with api.upload_session(cancel, lambda _: cancel.set()):
        with pytest.raises(RequestCancelled):
            api.upload("private1", "1. e4 e5 *", "Private title")
    assert len(calls) == len(details) == 1
    detail = details[0]
    assert detail["operation"] == "Upload game" and detail["status"] == 429
    assert detail["endpoint"] == "POST /api/study/{study}/import-pgn"
    assert detail["retry_after"] == "95" and detail["app_wait"] == 95
    assert detail["request_number"] == detail["rejection"] == 1
    assert detail["message"] == "Too many requests. Please try later."
    assert "private1" not in format_details(details)
    api.close()


def test_missing_retry_header_is_distinct_from_app_wait():
    detail = describe_response("POST", "/api/study", httpx.Response(429), wait=60, rejection=1)
    assert detail["retry_after"] == "Not provided"
    assert detail["message"] == "[Empty response body]"
    text = format_details([detail])
    assert "Server Retry-After header: Not provided" in text
    assert "Wait chosen by app: 60 seconds" in text


@pytest.mark.parametrize("body", [
    {"error": '[White "Private Player"] 1. e4 e5 *'},
    {"error": "Invalid move Nf3"},
    {"error": "Invalid move e4"},
])
def test_messages_with_chess_content_are_omitted(body):
    detail = describe_response("POST", "/api/study/study001/import-pgn", httpx.Response(400, json=body))
    assert detail["message"] == "[Message omitted because it may contain PGN/game data.]"


def test_credentials_and_submitted_content_are_redacted():
    token = "private-secret-credential"
    response = httpx.Response(429, json={
        "error": f"Denied for Bearer {token}; password=secret-value; Private Player; Private chapter; Private comment",
        "access_token": "another-secret", "pgn": "1. e4 *"})
    detail = describe_response("POST", "/api/study/study001/import-pgn", response, token=token,
        submitted={"name": "Private chapter", "pgn": '[White "Private Player"]\n\n1. e4 {Private comment} *'})
    text = format_details([detail])
    for secret in (token, "secret-value", "another-secret", "1. e4", "Private Player", "Private chapter", "Private comment"):
        assert secret not in text


def test_html_error_text_is_readable_without_script_or_attributes():
    response = httpx.Response(429, text='<html><head><style>.secret {}</style></head><body><h1>Too Many Requests</h1>'
        '<p title="private attribute">Please wait.</p><script>private_script()</script></body></html>')
    detail = describe_response("GET", "/api/study/by/private-user", response)
    assert detail["message"] == "Too Many Requests Please wait."
    assert "private" not in format_details([detail])


def test_success_does_not_create_failure_detail_or_change_request_count():
    details, calls = [], []
    api, clock = simulated_client(lambda request: calls.append(request) or httpx.Response(200))
    api.on_diagnostic = details.append
    api.request("GET", "/synthetic")
    assert len(calls) == 1 and details == []
    api.close()
