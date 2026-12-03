import gzip
import json
import socket

import httpx
import pytest

from app.analysis.annual import (
    AnalysisScope,
    Authorization,
    SelectedMessage,
    prepare_analysis,
    run_analysis,
)
from app.analysis.openai_compatible import OpenAICompatibleProvider, provider_destination_id

URL = "https://example.invalid/v1"
MODEL = "test-model"
KEY = "synthetic-key-not-real"


def selection():
    scope = AnalysisScope(
        account_id="private-account",
        kind="person",
        conversation_id="friend",
        start_timestamp=100,
        end_timestamp=200,
    )
    messages = [
        SelectedMessage(
            account_id="private-account",
            conversation_id="friend",
            message_id="private-id",
            timestamp=123,
            text="synthetic text",
        )
    ]
    return scope, messages


def provider(handler, *, url=URL, model=MODEL):
    scope, messages = selection()
    destination = provider_destination_id(url, model)
    plan = prepare_analysis(scope, messages, provider_id=destination)
    auth = Authorization(approved=True, provider_id=destination, plan_digest=plan.digest)
    instance = OpenAICompatibleProvider(
        base_url=url,
        model=model,
        api_key=KEY,
        plan=plan,
        authorization=auth,
        transport=httpx.MockTransport(handler),
    )
    return instance, plan, auth


def completion(content, *, finish="stop", refusal=None):
    return {
        "choices": [{"finish_reason": finish, "message": {"content": content, "refusal": refusal}}]
    }


def test_mocked_transport_is_bound_to_approval_and_never_uses_network(monkeypatch):
    def reject_network(*_args, **_kwargs):
        raise AssertionError("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    calls = []

    def handler(request):
        calls.append(request)
        assert str(request.url) == "https://example.invalid/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + KEY
        assert request.headers["Accept-Encoding"] == "identity"
        body = json.loads(request.content)
        assert body["store"] is False and body["max_completion_tokens"] == 2048
        assert body["response_format"]["json_schema"]["strict"] is True
        schema = body["response_format"]["json_schema"]["schema"]
        assert "maxItems" not in schema["properties"]["findings"]
        user = json.loads(body["messages"][1]["content"])
        if "messages" in user:
            refs = [user["messages"][0]["reference"]]
        else:
            refs = user["parts"][0]["findings"][0]["evidence"]
        content = json.dumps({"findings": [{"interpretation": "theme", "evidence": refs}]})
        return httpx.Response(200, json=completion(content))

    instance, plan, auth = provider(handler)
    with pytest.raises(PermissionError, match="authorized analysis"):
        instance.complete(stage="map", payload={"instruction": "x"}, json_schema={})
    scope, messages = selection()
    result = run_analysis(
        scope, messages, provider_id=plan.provider_id, provider=instance, authorization=auth
    )
    assert len(calls) == 2 and len(result.findings) == 1
    assert result.findings[0].sources[0].message_id == "private-id"
    request_body = calls[0].content.decode()
    assert "private-account" not in request_body and "private-id" not in request_body
    assert KEY not in repr(instance)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.invalid/v1",
        "http://127.0.0.1:10392/v1",
        "https://user:pass@host/v1",
        "https://host/v1?key=secret",
        "https://host/v1#fragment",
        "https://host/a/../b",
        "https://host:0/v1",
        " https://host/v1",
        "https://host/\npath",
    ],
)
def test_invalid_destinations_are_rejected(url):
    with pytest.raises(ValueError):
        provider_destination_id(url, MODEL)


def test_destination_changes_for_model_or_url():
    assert provider_destination_id(URL, MODEL) != provider_destination_id(URL, "other")
    assert provider_destination_id(URL, MODEL) != provider_destination_id(
        "https://other.invalid/v1", MODEL
    )


def test_constructor_requires_approval_for_exact_destination():
    scope, messages = selection()
    destination = provider_destination_id(URL, MODEL)
    plan = prepare_analysis(scope, messages, provider_id=destination)
    auth = Authorization(approved=False, provider_id=destination, plan_digest=plan.digest)
    with pytest.raises(PermissionError):
        OpenAICompatibleProvider(
            base_url=URL,
            model=MODEL,
            api_key=KEY,
            plan=plan,
            authorization=auth,
            transport=httpx.MockTransport(lambda _: None),
        )


def test_api_key_is_rejected_in_url_path_before_transport_creation():
    url = "https://example.invalid/" + KEY + "/v1"
    scope, messages = selection()
    destination = provider_destination_id(url, MODEL)
    plan = prepare_analysis(scope, messages, provider_id=destination)
    auth = Authorization(approved=True, provider_id=destination, plan_digest=plan.digest)
    with pytest.raises(ValueError, match="credential") as error:
        OpenAICompatibleProvider(
            base_url=url,
            model=MODEL,
            api_key=KEY,
            plan=plan,
            authorization=auth,
            transport=httpx.MockTransport(lambda _: None),
        )
    assert KEY not in str(error.value)


def test_run_cannot_exceed_approved_call_budget():
    count = 0

    def handler(request):
        nonlocal count
        count += 1
        user = json.loads(json.loads(request.content)["messages"][1]["content"])
        refs = (
            [user["messages"][0]["reference"]]
            if "messages" in user
            else user["parts"][0]["findings"][0]["evidence"]
        )
        return httpx.Response(
            200,
            json=completion(
                json.dumps({"findings": [{"interpretation": "theme", "evidence": refs}]})
            ),
        )

    instance, plan, auth = provider(handler)
    scope, messages = selection()
    run_analysis(
        scope, messages, provider_id=plan.provider_id, provider=instance, authorization=auth
    )
    with pytest.raises(ValueError, match="provider failed"):
        run_analysis(
            scope, messages, provider_id=plan.provider_id, provider=instance, authorization=auth
        )
    assert count == plan.maximum_provider_calls == 2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302, headers={"location": "https://other.invalid"}),
        httpx.Response(500, text="synthetic server secret"),
        httpx.Response(200, json=completion("{}", finish="length")),
        httpx.Response(200, json=completion(None, refusal="synthetic refusal")),
        httpx.Response(200, content=b"not json synthetic secret"),
        httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b"test")),
        httpx.Response(200, content=b"x" * (256 * 1024 + 1)),
        httpx.Response(200, content=b'{"choices":[],"choices":[]}'),
    ],
)
def test_response_failures_are_sanitized_and_never_retried(response):
    count = 0

    def handler(_request):
        nonlocal count
        count += 1
        return response

    instance, plan, auth = provider(handler)
    scope, messages = selection()
    with pytest.raises(ValueError) as error:
        run_analysis(
            scope, messages, provider_id=plan.provider_id, provider=instance, authorization=auth
        )
    assert count == 1
    assert "synthetic" not in str(error.value) and KEY not in str(error.value)


def test_provider_for_different_approved_input_is_rejected_before_request():
    called = []
    instance, plan, _auth = provider(lambda request: called.append(request))
    scope, messages = selection()
    other = [messages[0].model_copy(update={"text": "another selection"})]
    other_plan = prepare_analysis(scope, other, provider_id=plan.provider_id)
    other_auth = Authorization(
        approved=True, provider_id=plan.provider_id, plan_digest=other_plan.digest
    )
    with pytest.raises(PermissionError, match="plan"):
        run_analysis(
            scope, other, provider_id=plan.provider_id, provider=instance, authorization=other_auth
        )
    assert called == []
