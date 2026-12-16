import io
import json
from urllib.error import HTTPError, URLError

import pytest

from app.services import ai_explanations


@pytest.mark.parametrize(
    ("status_code", "error_status", "message", "fallback_reason"),
    [
        (400, "INVALID_ARGUMENT", "API key not valid: hidden-test-key", "INVALID_API_KEY"),
        (429, "RESOURCE_EXHAUSTED", "Quota exceeded", "QUOTA_EXCEEDED"),
        (404, "NOT_FOUND", "Model not found", "MODEL_UNAVAILABLE"),
        (403, "PERMISSION_DENIED", "Permission denied", "PERMISSION_DENIED"),
        (500, "INTERNAL", "Temporary provider error", "PROVIDER_UNAVAILABLE"),
    ],
)
def test_gemini_http_errors_are_classified_without_echoing_secrets(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    error_status: str,
    message: str,
    fallback_reason: str,
) -> None:
    secret = "hidden-test-key"
    body = json.dumps(
        {"error": {"status": error_status, "message": message}}
    ).encode()

    def reject_request(*args, **kwargs):
        raise HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            status_code,
            "test provider response",
            None,
            io.BytesIO(body),
        )

    monkeypatch.setattr(ai_explanations, "urlopen", reject_request)

    with pytest.raises(ai_explanations.AIProviderError) as error:
        ai_explanations._request_completion(
            provider="gemini",
            base_url=ai_explanations._GEMINI_OPENAI_BASE_URL,
            api_key=secret,
            model="gemini-4-hydrogen",
            timeout_seconds=1,
            context={},
        )

    assert error.value.fallback_reason == fallback_reason
    assert secret not in str(error.value)


def test_gemini_network_failure_keeps_deterministic_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_request(*args, **kwargs):
        raise URLError("network unavailable")

    monkeypatch.setattr(ai_explanations, "urlopen", fail_request)

    with pytest.raises(ai_explanations.AIProviderError) as error:
        ai_explanations._request_completion(
            provider="gemini",
            base_url=ai_explanations._GEMINI_OPENAI_BASE_URL,
            api_key="hidden-test-key",
            model="gemini-4-hydrogen",
            timeout_seconds=1,
            context={},
        )

    assert error.value.fallback_reason == "PROVIDER_UNAVAILABLE"
