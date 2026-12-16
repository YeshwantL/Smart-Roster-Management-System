import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

from app.config import get_settings
from app.services.ai_explanations import (
    AIProviderError,
    _AIExplanationPayload,
    _GEMINI_OPENAI_BASE_URL,
    _request_completion,
)


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    settings = get_settings()
    if not settings.gemini_api_key:
        print("Set GEMINI_API_KEY in backend\\.env before testing.", file=sys.stderr)
        return 2

    try:
        response = _request_completion(
            provider="gemini",
            base_url=_GEMINI_OPENAI_BASE_URL,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.ai_timeout_seconds,
            context={"connectivity_test": True, "backup_candidates": []},
        )
        _AIExplanationPayload.model_validate_json(response)
    except AIProviderError as exc:
        reason = exc.fallback_reason or "PROVIDER_UNAVAILABLE"
        print(f"Gemini connectivity check failed ({reason}).", file=sys.stderr)
        return 1
    except (ValidationError, ValueError, TypeError):
        print(
            "Gemini connectivity check failed (INVALID_OR_INCOMPLETE_RESPONSE).",
            file=sys.stderr,
        )
        return 1

    print(f"Gemini connectivity OK (model {settings.gemini_model}). API key not shown.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
