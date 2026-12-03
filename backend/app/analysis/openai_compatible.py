"""OpenAI-compatible transport for explicitly approved analysis plans.

This is not registered with a route or a configuration UI. No real model is
called during development. The application must obtain actual user consent and
bind the displayed destination to the supplied URL before enabling this class.
"""

import hashlib
import json
import re
import secrets
import threading
from urllib.parse import urlsplit

import httpx

from app.analysis.annual import _ACTIVE_PLAN, AnalysisPlan, Authorization

_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_REQUEST_BYTES = 1024 * 1024


def _destination(base_url: str, model: str) -> tuple[str, str]:
    if not isinstance(base_url, str) or not isinstance(model, str):
        raise ValueError("invalid provider configuration")
    try:
        parsed = urlsplit(base_url)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid provider configuration") from None
    if (
        base_url != base_url.strip()
        or any(ord(char) < 32 or ord(char) == 127 for char in base_url)
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or port == 0
        or any(part in (".", "..") for part in parsed.path.split("/"))
        or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", model)
    ):
        raise ValueError("provider requires an HTTPS URL and valid model")
    # OpenAI-compatible server base paths differ, so preserve the explicit path.
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    authority = host + (f":{port}" if port else "")
    endpoint = f"https://{authority}{parsed.path.rstrip('/')}/chat/completions"
    identity = hashlib.sha256((endpoint + "\n" + model).encode("utf-8")).hexdigest()
    return endpoint, "provider-" + identity[:48]


def provider_destination_id(base_url: str, model: str) -> str:
    """Stable opaque identity binds approval to the configured URL and model."""
    return _destination(base_url, model)[1]


def _wire_schema(value):
    """Remove constraints unsupported by some structured-output implementations.

    Full constraints remain enforced locally by the annual orchestrator.
    """
    unsupported = {"minLength", "maxLength", "minItems", "maxItems"}
    if isinstance(value, dict):
        return {key: _wire_schema(item) for key, item in value.items() if key not in unsupported}
    if isinstance(value, list):
        return [_wire_schema(item) for item in value]
    return value


class OpenAICompatibleProvider:
    """Bounded transport; the caller must not log this instance or its request bodies."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        plan: AnalysisPlan,
        authorization: Authorization,
        transport: httpx.MockTransport | None = None,
    ):
        endpoint, destination = _destination(base_url, model)
        if (
            not isinstance(api_key, str)
            or not api_key.strip()
            or "\n" in api_key
            or "\r" in api_key
            or api_key in base_url
        ):
            raise ValueError("invalid provider credential")
        if (
            not isinstance(plan, AnalysisPlan)
            or not isinstance(authorization, Authorization)
            or authorization.approved is not True
            or plan.provider_id != destination
            or authorization.provider_id != destination
            or not isinstance(plan.digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", plan.digest)
            or not isinstance(authorization.plan_digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", authorization.plan_digest)
            or not secrets.compare_digest(authorization.plan_digest, plan.digest)
            or not isinstance(plan.maximum_provider_calls, int)
            or isinstance(plan.maximum_provider_calls, bool)
            or not 1 <= plan.maximum_provider_calls <= 20000
        ):
            raise PermissionError("explicit approval for this plan and destination is required")
        if transport is not None and not isinstance(transport, httpx.MockTransport):
            raise ValueError("custom transports are limited to offline tests")
        self.destination_id = destination
        self.approved_plan_digest = plan.digest
        self._endpoint = endpoint
        self._model = model
        self._api_key = api_key
        self._remaining_calls = plan.maximum_provider_calls
        self._budget_lock = threading.Lock()
        self._transport = transport

    def complete(self, *, stage: str, payload: dict, json_schema: dict) -> str:
        if _ACTIVE_PLAN.get() != self.approved_plan_digest:
            raise PermissionError("provider requires an authorized analysis run")
        if stage not in ("map", "reduce", "final") or not isinstance(payload, dict):
            raise ValueError("invalid analysis stage")
        if not isinstance(json_schema, dict) or not isinstance(payload.get("instruction"), str):
            raise ValueError("invalid structured output request")
        request = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": payload["instruction"]},
                {
                    "role": "user",
                    "content": json.dumps(
                        {key: value for key, value in payload.items() if key != "instruction"},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "annual_findings",
                    "strict": True,
                    "schema": _wire_schema(json_schema),
                },
            },
            "store": False,
            "max_completion_tokens": 2048,
        }
        try:
            encoded = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) > _MAX_REQUEST_BYTES:
                raise ValueError("analysis request exceeds size limit")
            with self._budget_lock:
                if self._remaining_calls <= 0:
                    raise ValueError("approved provider call limit exhausted")
                self._remaining_calls -= 1
            with httpx.Client(
                transport=self._transport, timeout=30, trust_env=False, follow_redirects=False
            ) as client:
                with client.stream(
                    "POST",
                    self._endpoint,
                    content=encoded,
                    headers={
                        "Authorization": "Bearer " + self._api_key,
                        "Content-Type": "application/json",
                        "Accept-Encoding": "identity",
                    },
                ) as response:
                    if response.status_code != 200:
                        raise ValueError("provider request failed")
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ValueError("compressed provider responses are not accepted")
                    parts = bytearray()
                    for chunk in response.iter_bytes():
                        if len(chunk) > _MAX_RESPONSE_BYTES - len(parts):
                            raise ValueError("provider response exceeds size limit")
                        parts.extend(chunk)

            def unique_object(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate provider response key")
                    result[key] = value
                return result

            def reject_constant(_value):
                raise ValueError("invalid provider response number")

            document = json.loads(
                parts.decode("utf-8"),
                object_pairs_hook=unique_object,
                parse_constant=reject_constant,
            )
            choices = document.get("choices") if isinstance(document, dict) else None
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError("invalid provider response")
            choice = choices[0]
            message = choice.get("message") if isinstance(choice, dict) else None
            if (
                not isinstance(choice, dict)
                or choice.get("finish_reason") != "stop"
                or not isinstance(message, dict)
                or message.get("refusal")
                or not isinstance(message.get("content"), str)
            ):
                raise ValueError("provider response was incomplete or refused")
            return message["content"]
        except (httpx.HTTPError, UnicodeError, json.JSONDecodeError, TypeError):
            # HTTP exceptions can include sensitive request data; never forward them.
            raise ValueError("provider request or response failed") from None
