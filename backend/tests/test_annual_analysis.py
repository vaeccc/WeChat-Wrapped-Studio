import json
import socket

import pytest

from app.analysis.annual import (
    AnalysisScope,
    Authorization,
    SelectedMessage,
    prepare_analysis,
    run_analysis,
)


def scope(kind="all", conversation=None):
    return AnalysisScope(
        account_id="private-account",
        kind=kind,
        conversation_id=conversation,
        start_timestamp=100,
        end_timestamp=200,
    )


def messages(count=5):
    return [
        SelectedMessage(
            account_id="private-account",
            conversation_id="private-conversation",
            message_id=f"private-id-{i}",
            timestamp=100 + i,
            text=f"synthetic text {i}",
        )
        for i in range(count)
    ]


class FakeProvider:
    def __init__(self, destination_id="local-test"):
        self.destination_id = destination_id
        self.calls = []

    def complete(self, *, stage, payload, json_schema):
        self.calls.append((stage, payload, json_schema))
        if stage == "map":
            refs = [payload["messages"][0]["reference"]]
        else:
            refs = list(
                dict.fromkeys(
                    ref
                    for part in payload["parts"]
                    for finding in part["findings"]
                    for ref in finding["evidence"]
                )
            )[:30]
        return json.dumps({"findings": [{"interpretation": "synthetic theme", "evidence": refs}]})


def approve(plan):
    return Authorization(approved=True, provider_id=plan.provider_id, plan_digest=plan.digest)


def test_map_reduce_final_uses_pseudonyms_and_sources_without_network(monkeypatch):
    def reject_network(*args, **kwargs):
        raise AssertionError("unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    provider = FakeProvider()
    plan = prepare_analysis(scope(), messages(), provider_id="local-test", max_messages=1, fan_in=2)
    assert plan.chunk_count == 5 and plan.maximum_provider_calls == 11
    result = run_analysis(
        scope(),
        messages(),
        provider_id="local-test",
        provider=provider,
        authorization=approve(plan),
        max_messages=1,
        fan_in=2,
    )
    assert [call[0] for call in provider.calls] == ["map"] * 5 + ["reduce"] * 5 + ["final"]
    assert len(result.findings) == 1 and len(result.findings[0].sources) == 5
    assert result.findings[0].sources[0].message_id == "private-id-0"
    assert not result.coverage_verified and not result.narrative_verified
    sent = json.dumps(provider.calls, ensure_ascii=False)
    assert "private-account" not in sent and "private-conversation" not in sent
    assert "private-id-" not in sent and "synthetic text" in sent
    assert "private-id-" not in repr(result) and "synthetic theme" not in repr(result)


def test_approval_must_match_content_provider_and_fan_in_before_any_call():
    provider = FakeProvider("provider-a")
    plan = prepare_analysis(
        scope(), messages(2), provider_id="provider-a", max_messages=1, fan_in=2
    )
    modified = messages(2)
    modified[0] = modified[0].model_copy(update={"text": "changed"})
    for chosen, provider_id, fan_in in [
        (modified, "provider-a", 2),
        (messages(2), "provider-b", 2),
        (messages(2), "provider-a", 3),
    ]:
        with pytest.raises(PermissionError):
            run_analysis(
                scope(),
                chosen,
                provider_id=provider_id,
                provider=provider,
                authorization=approve(plan),
                max_messages=1,
                fan_in=fan_in,
            )
    assert provider.calls == []


def test_injected_provider_destination_must_match_approval():
    provider = FakeProvider("other-target")
    plan = prepare_analysis(scope(), messages(1), provider_id="test")
    with pytest.raises(PermissionError, match="destination"):
        run_analysis(
            scope(), messages(1), provider_id="test", provider=provider, authorization=approve(plan)
        )
    assert provider.calls == []


def test_malformed_approval_digest_never_reaches_provider():
    provider = FakeProvider("test")
    approval = Authorization(approved=True, provider_id="test", plan_digest="错误")
    with pytest.raises(PermissionError):
        run_analysis(
            scope(), messages(1), provider_id="test", provider=provider, authorization=approval
        )
    assert provider.calls == []


def test_map_cannot_reference_message_from_another_chunk():
    class WrongEvidence:
        destination_id = "test"

        def complete(self, **_kwargs):
            return '{"findings":[{"interpretation":"x","evidence":["m2"]}]}'

    plan = prepare_analysis(scope(), messages(2), provider_id="test", max_messages=1)
    with pytest.raises(ValueError, match="unknown evidence"):
        run_analysis(
            scope(),
            messages(2),
            provider_id="test",
            provider=WrongEvidence(),
            authorization=approve(plan),
            max_messages=1,
        )


def test_scope_duplicate_and_oversized_input_fail_before_consent():
    with pytest.raises(ValueError, match="scope"):
        prepare_analysis(scope("person", "other"), messages(1), provider_id="test")
    with pytest.raises(ValueError, match="duplicate"):
        prepare_analysis(scope(), [messages(1)[0], messages(1)[0]], provider_id="test")
    with pytest.raises(ValueError, match="chunk limit"):
        prepare_analysis(scope(), messages(1), provider_id="test", max_characters=1)
    with pytest.raises(ValueError, match="invalid analysis input"):
        prepare_analysis(scope(), messages(1), provider_id="https://example.invalid/key")


def test_group_scope_and_end_boundary_are_checked_before_provider_calls():
    group_scope = scope("group", "private-conversation")
    selected = messages(1)
    plan = prepare_analysis(group_scope, selected, provider_id="test")
    provider = FakeProvider("test")
    result = run_analysis(
        group_scope, selected, provider_id="test", provider=provider, authorization=approve(plan)
    )
    assert result.findings and provider.calls[0][1]["report_scope"] == "group"
    outside = [selected[0].model_copy(update={"timestamp": 200})]
    with pytest.raises(ValueError, match="scope"):
        prepare_analysis(group_scope, outside, provider_id="test")
    wrong_account = [selected[0].model_copy(update={"account_id": "other"})]
    with pytest.raises(ValueError, match="scope"):
        prepare_analysis(group_scope, wrong_account, provider_id="test")


def test_analysis_limits_and_invalid_reconstructed_models_fail_closed():
    invalid = [messages(1)[0].model_copy(update={"text": ""})]
    with pytest.raises(ValueError, match="invalid selected message"):
        prepare_analysis(scope(), invalid, provider_id="test")
    with pytest.raises(ValueError, match="limits"):
        prepare_analysis(scope(), messages(1), provider_id="test", fan_in=1)


@pytest.mark.parametrize(
    "response",
    [
        '{"findings": [{"interpretation":"x","evidence":["unknown"]}]}',
        '{"findings": [], "extra": "secret"}',
        '{"findings": [], "findings": []}',
        '{"findings": [{"interpretation":"x","evidence":[]}]}',
        '{"findings": NaN}',
        "not json containing secret",
    ],
)
def test_invalid_response_fails_closed_without_leaking_text(response):
    class BadProvider:
        destination_id = "test"

        def complete(self, **_kwargs):
            return response

    plan = prepare_analysis(scope(), messages(1), provider_id="test")
    with pytest.raises(ValueError) as error:
        run_analysis(
            scope(),
            messages(1),
            provider_id="test",
            provider=BadProvider(),
            authorization=approve(plan),
        )
    assert "secret" not in str(error.value)


def test_provider_exceptions_are_sanitized():
    class BadProvider:
        destination_id = "test"

        def complete(self, **_kwargs):
            raise RuntimeError("synthetic private text")

    plan = prepare_analysis(scope(), messages(1), provider_id="test")
    with pytest.raises(ValueError, match="provider failed") as error:
        run_analysis(
            scope(),
            messages(1),
            provider_id="test",
            provider=BadProvider(),
            authorization=approve(plan),
        )
    assert "private" not in str(error.value) and error.value.__suppress_context__


def test_empty_findings_do_not_create_invented_final_story():
    class EmptyProvider:
        destination_id = "test"

        def __init__(self):
            self.stages = []

        def complete(self, *, stage, **_kwargs):
            self.stages.append(stage)
            return '{"findings": []}'

    provider = EmptyProvider()
    plan = prepare_analysis(scope(), messages(1), provider_id="test")
    result = run_analysis(
        scope(), messages(1), provider_id="test", provider=provider, authorization=approve(plan)
    )
    assert result.findings == () and provider.stages == ["map"]
