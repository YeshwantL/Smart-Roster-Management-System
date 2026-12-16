import json
import logging
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    Brand,
    Employee,
    Process,
    RosterConflict,
    RosterEditAudit,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
)
from app.schemas.rosters import (
    RosterBackupExplanation,
    RosterConflictExplanationResponse,
)

logger = logging.getLogger(__name__)

_GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


class AIProviderError(RuntimeError):
    def __init__(
        self, message: str, *, fallback_reason: str | None = None
    ) -> None:
        super().__init__(message)
        self.fallback_reason = fallback_reason


class _CandidateExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_number: int = Field(ge=1)
    explanation: str = Field(min_length=8, max_length=500)

    @field_validator("explanation")
    @classmethod
    def require_candidate_explanation(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Candidate explanations cannot be blank.")
        return value


class _AIExplanationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation: str = Field(min_length=8, max_length=1200)
    coverage_explanation: str = Field(min_length=8, max_length=700)
    backup_assessments: list[_CandidateExplanation]
    next_steps: list[str] = Field(min_length=1, max_length=5)
    change_summary: str = Field(min_length=3, max_length=500)

    @field_validator(
        "explanation",
        "coverage_explanation",
        "change_summary",
    )
    @classmethod
    def require_nonblank_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Explanation fields cannot be blank.")
        return value

    @field_validator("next_steps")
    @classmethod
    def require_nonblank_steps(cls, value: list[str]) -> list[str]:
        cleaned = [step.strip() for step in value]
        if any(not step for step in cleaned):
            raise ValueError("Next-step suggestions cannot be blank.")
        return cleaned


def _entry_description(db: Session, entry_id: UUID) -> str | None:
    entry = db.get(RosterEntry, entry_id)
    if entry is None:
        return None
    employee = db.get(Employee, entry.employee_id)
    brand = db.get(Brand, entry.brand_id)
    process = db.get(Process, entry.process_id)
    employee_label = employee.full_name if employee is not None else "Unknown employee"
    brand_label = brand.name if brand is not None else "Unknown brand"
    process_label = process.name if process is not None else "Unknown process"
    return (
        f"{employee_label} — {brand_label} / {process_label}, {entry.work_date}, "
        f"{entry.shift_code} ({entry.start_time:%H:%M}-{entry.end_time:%H:%M})"
    )


def _affected_assignments(db: Session, conflict: RosterConflict) -> list[str]:
    descriptions = []
    seen: set[UUID] = set()
    for entry_id in (conflict.affected_entry_id, conflict.related_entry_id):
        if entry_id is None or entry_id in seen:
            continue
        seen.add(entry_id)
        description = _entry_description(db, entry_id)
        if description:
            descriptions.append(description)
    if not descriptions and conflict.employee_id is not None:
        employee = db.get(Employee, conflict.employee_id)
        name = employee.full_name if employee is not None else "Unknown employee"
        descriptions.append(f"{name} is affected; no roster entry is linked to this conflict.")
    if not descriptions and conflict.conflict_type.value in {
        "UNCOVERED_SHIFT",
        "INSUFFICIENT_STAFFING",
    }:
        descriptions.append("No employee assignment currently covers the required shift.")
    return descriptions


def _latest_change_summary(db: Session, roster: RosterVersion) -> tuple[str, dict[str, Any]]:
    audit = db.scalar(
        select(RosterEditAudit)
        .where(RosterEditAudit.roster_version_id == roster.id)
        .order_by(RosterEditAudit.created_at.desc(), RosterEditAudit.id.desc())
        .limit(1)
    )
    if audit is None:
        return "No recorded roster edits are linked to this version.", {
            "recorded": False
        }

    changes = audit.changes if isinstance(audit.changes, dict) else {}
    safe_change: dict[str, Any] = {"recorded": True, "action": audit.action}
    descriptions = []
    for side in ("before", "after"):
        snapshot = changes.get(side)
        if not isinstance(snapshot, dict):
            continue
        safe_snapshot = {
            key: snapshot[key]
            for key in (
                "work_date",
                "brand_name",
                "process_name",
                "shift_code",
                "start_time",
                "end_time",
            )
            if isinstance(snapshot.get(key), str)
        }
        safe_change[side] = safe_snapshot
        if safe_snapshot:
            descriptions.append(
                f"{side}: "
                + ", ".join(f"{key}={value}" for key, value in safe_snapshot.items())
            )
    summary = f"Latest recorded roster edit: {audit.action}"
    if descriptions:
        summary += "; " + "; ".join(descriptions)
    return summary, safe_change


def _coverage_facts(conflict: RosterConflict) -> dict[str, int | float]:
    allowed_keys = (
        "minimum_staff",
        "assigned_staff",
        "maximum_staff",
        "actual_minutes",
        "limit_minutes",
    )
    return {
        key: value
        for key in allowed_keys
        if isinstance((value := conflict.details.get(key)), (int, float))
        and not isinstance(value, bool)
    }


def _candidate_facts(conflict: RosterConflict) -> list[dict[str, Any]]:
    safe_candidates = []
    for index, recommendation in enumerate(conflict.backup_recommendations, start=1):
        if not isinstance(recommendation, dict):
            continue
        reasons = recommendation.get("reasons", [])
        safe_candidates.append(
            {
                "candidate_number": index,
                "action": recommendation.get("action"),
                "score": recommendation.get("score"),
                "reasons": [reason for reason in reasons if isinstance(reason, str)]
                if isinstance(reasons, list)
                else [],
                "daily_minutes_after": recommendation.get("daily_minutes_after"),
                "weekly_minutes_after": recommendation.get("weekly_minutes_after"),
            }
        )
    return safe_candidates


def _proposed_backup_assessment(
    conflict: RosterConflict, proposed_employee_id: UUID | None
) -> str | None:
    if proposed_employee_id is None:
        return None
    for index, recommendation in enumerate(conflict.backup_recommendations, start=1):
        if (
            isinstance(recommendation, dict)
            and recommendation.get("employee_id") == str(proposed_employee_id)
        ):
            reasons = recommendation.get("reasons", [])
            reason_text = (
                "; ".join(reason for reason in reasons if isinstance(reason, str))
                if isinstance(reasons, list)
                else ""
            )
            return (
                f"Candidate #{index} appears in the latest deterministic backup "
                f"recommendations. Recorded checks: {reason_text or 'no reason details recorded'}. "
                "The roster edit must still be revalidated before use."
            )
    return (
        "This employee is not in the latest deterministic backup recommendations, "
        "so suitability is not established. Run a fresh conflict scan and rely on "
        "deterministic validation before making any change."
    )


def _deterministic_coverage(conflict: RosterConflict) -> str:
    facts = _coverage_facts(conflict)
    minimum = facts.get("minimum_staff")
    assigned = facts.get("assigned_staff")
    if minimum is not None and assigned is not None:
        shortage = max(0, int(minimum) - int(assigned))
        return (
            f"The required minimum is {int(minimum)} staff; {int(assigned)} are "
            f"assigned, leaving a shortage of {shortage}."
        )
    maximum = facts.get("maximum_staff")
    if maximum is not None and assigned is not None:
        return (
            f"The configured maximum is {int(maximum)} staff, while "
            f"{int(assigned)} are assigned."
        )
    actual = facts.get("actual_minutes")
    limit = facts.get("limit_minutes")
    if actual is not None and limit is not None:
        return (
            f"The recorded workload is {int(actual)} minutes against a configured "
            f"limit of {int(limit)} minutes."
        )
    return (
        "The conflict record does not include numeric coverage details. Use the "
        "deterministic conflict and current roster coverage data for the exact count."
    )


def _fallback_response(
    roster: RosterVersion,
    conflict: RosterConflict,
    affected_assignments: list[str],
    candidates: list[dict[str, Any]],
    proposed_backup_assessment: str | None,
    change_summary: str,
    fallback_reason: str,
) -> RosterConflictExplanationResponse:
    if roster.solver_status != RosterSolverStatus.OPTIMAL and roster.solver_status != RosterSolverStatus.FEASIBLE:
        ai_explanation = (
            f"AI explanation was not used because the roster solver status is "
            f"{roster.solver_status.value}. This roster is not valid for publication."
        )
    else:
        ai_explanation = (
            f"AI explanation unavailable ({fallback_reason}). The deterministic "
            "conflict remains authoritative; no roster validity or assignment was changed."
        )

    backup_assessments = [
        RosterBackupExplanation(
            candidate_number=candidate["candidate_number"],
            explanation=(
                f"Deterministic backup candidate. "
                f"Recorded checks: {'; '.join(candidate['reasons']) or 'none recorded'}. "
                f"Projected load: {candidate['daily_minutes_after']} daily minutes and "
                f"{candidate['weekly_minutes_after']} weekly minutes. Revalidate before use."
            ),
        )
        for candidate in candidates
    ]
    next_steps = [conflict.suggested_resolution]
    if not candidates:
        next_steps.append(
            "No suitable backup was recorded; refresh the conflict scan after any data changes."
        )
    return RosterConflictExplanationResponse(
        conflict_id=conflict.id,
        roster_id=roster.id,
        solver_status=roster.solver_status,
        deterministic_explanation=conflict.explanation,
        ai_explanation=ai_explanation,
        coverage_explanation=_deterministic_coverage(conflict),
        affected_assignments=affected_assignments,
        backup_assessments=backup_assessments,
        proposed_backup_assessment=proposed_backup_assessment,
        next_steps=next_steps,
        change_summary=change_summary,
        explanation_source="DETERMINISTIC_FALLBACK",
        fallback_reason=fallback_reason,
    )


def _request_completion(
    provider: str,
    base_url: str,
    api_key: str,
    model: str,
    timeout_seconds: int,
    context: dict[str, Any],
) -> str:
    if provider not in {"openai", "openai_compatible", "gemini"}:
        raise AIProviderError(f"Unsupported AI model provider: {provider}")
    parsed_base_url = urlsplit(base_url)
    if (
        parsed_base_url.scheme not in {"https", "http"}
        or not parsed_base_url.hostname
        or parsed_base_url.username is not None
        or parsed_base_url.password is not None
    ):
        raise AIProviderError("AI_BASE_URL must be a valid HTTP(S) base URL.")
    if parsed_base_url.scheme == "http" and parsed_base_url.hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise AIProviderError("AI_BASE_URL must use HTTPS except for local providers.")

    system_prompt = (
        "Explain the supplied roster conflict using only its supplied facts. "
        "The deterministic scheduler and validator are authoritative. Never declare "
        "a roster valid, assess overall roster validity or constraint satisfaction, "
        "alter assignments, bypass a hard constraint, or recommend publishing. "
        "Do not invent availability, policies, employee identities, or "
        "facts. Candidate numbers refer to anonymized recommendations. If information "
        "is missing, say so. Return only JSON with keys: explanation, "
        "coverage_explanation, backup_assessments (array of candidate_number and "
        "explanation for every candidate), next_steps (array), and change_summary."
    )
    user_prompt = json.dumps(context, ensure_ascii=True, separators=(",", ":"))
    request_data = json.dumps(
        {
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=request_data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            raw_response = response.read(65537)
    except HTTPError as exc:
        raise AIProviderError(
            "AI provider rejected the request.",
            fallback_reason=_http_error_fallback_reason(exc),
        ) from exc
    except (TimeoutError, URLError, OSError) as exc:
        raise AIProviderError(
            "AI provider request failed.",
            fallback_reason="PROVIDER_UNAVAILABLE",
        ) from exc
    if len(raw_response) > 65536:
        raise AIProviderError("AI provider response exceeded the size limit.")
    try:
        completion = json.loads(raw_response)
        content = completion["choices"][0]["message"]["content"]
    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        raise AIProviderError("AI provider returned an unsupported response shape.") from exc
    if not isinstance(content, str):
        raise AIProviderError("AI provider returned non-text content.")
    return content


def _http_error_fallback_reason(error: HTTPError) -> str:
    try:
        payload = json.loads(error.read(4096))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    provider_error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(provider_error, dict):
        provider_error = {}
    error_status = str(provider_error.get("status", "")).upper()
    error_message = str(provider_error.get("message", "")).lower()
    details = provider_error.get("details")
    error_reasons = {
        str(detail.get("reason", "")).upper()
        for detail in details
        if isinstance(detail, dict)
    } if isinstance(details, list) else set()

    if error.code == 429 or error_status in {
        "RESOURCE_EXHAUSTED",
        "QUOTA_EXCEEDED",
    } or error_reasons.intersection(
        {"RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED", "RATE_LIMIT_EXCEEDED"}
    ):
        return "QUOTA_EXCEEDED"
    if (
        error.code == 404
        or error_status == "NOT_FOUND"
        or "MODEL_NOT_FOUND" in error_reasons
        or ("model" in error_message and "not found" in error_message)
    ):
        return "MODEL_UNAVAILABLE"
    if (
        error.code == 401
        or error_status == "UNAUTHENTICATED"
        or "API_KEY_INVALID" in error_reasons
        or "api key not valid" in error_message
        or "invalid api key" in error_message
    ):
        return "INVALID_API_KEY"
    if error.code == 403 or error_status == "PERMISSION_DENIED":
        return "PERMISSION_DENIED"
    if error.code == 400:
        return "INVALID_PROVIDER_REQUEST"
    return "PROVIDER_UNAVAILABLE"


def explain_roster_conflict(
    db: Session,
    roster: RosterVersion,
    conflict: RosterConflict,
    proposed_backup_employee_id: UUID | None = None,
) -> RosterConflictExplanationResponse:
    affected_assignments = _affected_assignments(db, conflict)
    candidates = _candidate_facts(conflict)
    proposed_assessment = _proposed_backup_assessment(
        conflict, proposed_backup_employee_id
    )
    change_summary, safe_change = _latest_change_summary(db, roster)
    settings = get_settings()

    if roster.solver_status not in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    }:
        reason = "NON_FEASIBLE_ROSTER"
        logger.info(
            "Skipping AI conflict explanation for non-feasible roster %s (%s)",
            roster.id,
            roster.solver_status.value,
        )
        return _fallback_response(
            roster,
            conflict,
            affected_assignments,
            candidates,
            proposed_assessment,
            change_summary,
            reason,
        )
    if not settings.gemini_api_key and not settings.ai_api_key:
        return _fallback_response(
            roster,
            conflict,
            affected_assignments,
            candidates,
            proposed_assessment,
            change_summary,
            "MISSING_API_KEY",
        )
    if settings.gemini_api_key:
        provider = "gemini"
        base_url = _GEMINI_OPENAI_BASE_URL
        api_key = settings.gemini_api_key
        model = settings.gemini_model
    else:
        provider = settings.ai_model_provider
        base_url = settings.ai_base_url
        api_key = settings.ai_api_key
        model = settings.ai_model

    context: dict[str, Any] = {
        "conflict_type": conflict.conflict_type.value,
        "severity": conflict.severity.value,
        "is_hard_constraint": conflict.is_hard_constraint,
        "date": conflict.work_date.isoformat(),
        "brand": conflict.brand.name if conflict.brand is not None else None,
        "process": conflict.process.name if conflict.process is not None else None,
        "solver_status": roster.solver_status.value,
        "coverage_facts": _coverage_facts(conflict),
        "affected_employee_present": conflict.employee_id is not None,
        "affected_assignments": [
            {
                "date": entry.work_date.isoformat(),
                "brand": entry.brand.name if entry.brand is not None else None,
                "process": entry.process.name if entry.process is not None else None,
                "shift": entry.shift_code,
                "start_time": entry.start_time.isoformat(),
                "end_time": entry.end_time.isoformat(),
            }
            for entry_id in (conflict.affected_entry_id, conflict.related_entry_id)
            if entry_id is not None
            and (entry := db.get(RosterEntry, entry_id)) is not None
        ],
        "backup_candidates": candidates,
        "latest_roster_change": safe_change,
        "proposed_backup_candidate_number": next(
            (
                index
                for index, recommendation in enumerate(
                    conflict.backup_recommendations, start=1
                )
                if proposed_backup_employee_id is not None
                and isinstance(recommendation, dict)
                and recommendation.get("employee_id")
                == str(proposed_backup_employee_id)
            ),
            None,
        ),
    }
    try:
        content = _request_completion(
            provider=provider,
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_seconds=settings.ai_timeout_seconds,
            context=context,
        )
        payload = _AIExplanationPayload.model_validate_json(content)
        expected_candidate_numbers = list(range(1, len(candidates) + 1))
        received_candidate_numbers = [
            candidate.candidate_number for candidate in payload.backup_assessments
        ]
        if sorted(received_candidate_numbers) != expected_candidate_numbers:
            raise AIProviderError(
                "AI provider did not explain every supplied backup candidate."
            )
        generated_text = " ".join(
            [
                payload.explanation,
                payload.coverage_explanation,
                payload.change_summary,
                *payload.next_steps,
                *(item.explanation for item in payload.backup_assessments),
            ]
        )
        if re.search(
            r"\b(?:roster|schedule)\s+(?:is|looks|appears|seems)\s+valid\b"
            r"|\bvalid\s+(?:roster|schedule)\b"
            r"|\b(?:safe|ready)\s+to\s+publish\b"
            r"|\ball\s+(?:hard\s+)?constraints\s+(?:are\s+)?(?:met|satisfied)\b"
            r"|\bno\s+(?:hard\s+)?(?:conflicts|violations)\b"
            r"|\bpublish(?:es|ed|ing)?\b",
            generated_text,
            flags=re.IGNORECASE,
        ):
            raise AIProviderError(
                "AI provider returned an unsupported validity or publication claim."
            )
    except AIProviderError as exc:
        message = str(exc).lower()
        if exc.fallback_reason is not None:
            fallback_reason = exc.fallback_reason
        elif "unsupported ai model provider" in message:
            fallback_reason = "UNSUPPORTED_PROVIDER"
        elif any(
            marker in message
            for marker in ("response", "candidate", "unsupported")
        ):
            fallback_reason = "UNSUPPORTED_OR_INCOMPLETE_RESPONSE"
        else:
            fallback_reason = "PROVIDER_UNAVAILABLE"
        logger.warning(
            "AI conflict explanation fell back to deterministic output (%s)",
            fallback_reason,
        )
        return _fallback_response(
            roster,
            conflict,
            affected_assignments,
            candidates,
            proposed_assessment,
            change_summary,
            fallback_reason,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        logger.warning(
            "AI conflict explanation response was invalid; using deterministic output (%s)",
            type(exc).__name__,
        )
        return _fallback_response(
            roster,
            conflict,
            affected_assignments,
            candidates,
            proposed_assessment,
            change_summary,
            "UNSUPPORTED_OR_INCOMPLETE_RESPONSE",
        )

    return RosterConflictExplanationResponse(
        conflict_id=conflict.id,
        roster_id=roster.id,
        solver_status=roster.solver_status,
        deterministic_explanation=conflict.explanation,
        ai_explanation=payload.explanation,
        coverage_explanation=payload.coverage_explanation,
        affected_assignments=affected_assignments,
        backup_assessments=[
            RosterBackupExplanation(
                candidate_number=candidate.candidate_number,
                explanation=candidate.explanation,
            )
            for candidate in payload.backup_assessments
        ],
        proposed_backup_assessment=proposed_assessment,
        next_steps=payload.next_steps,
        change_summary=payload.change_summary,
        explanation_source="AI",
        fallback_reason=None,
    )
