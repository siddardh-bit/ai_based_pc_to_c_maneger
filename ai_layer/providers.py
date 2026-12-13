"""Offline and opt-in providers for typed advisory opinions."""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Mapping, Protocol

from .contracts import (
    AdvisoryContext,
    AdvisorySignal,
    AdvisorRole,
    AgentOpinion,
    ContractValidationError,
    DataScope,
    Recommendation,
    UncertaintyAssessment,
    UncertaintyLevel,
)


DEFAULT_BASE_URL = "http://localhost:20128/v1"
_ROLE_SIGNALS: dict[AdvisorRole, frozenset[AdvisorySignal]] = {
    AdvisorRole.HOUSEHOLD_ADVOCATE: frozenset(
        {AdvisorySignal.ESSENTIAL_LOAD_AT_RISK, AdvisorySignal.INPUT_STALE}
    ),
    AdvisorRole.FORECAST_ANALYST: frozenset(
        {AdvisorySignal.FORECAST_UNCERTAIN, AdvisorySignal.INPUT_STALE}
    ),
    AdvisorRole.MARKET_ANALYST: frozenset({AdvisorySignal.COST_OUTLIER}),
    AdvisorRole.SAFETY_REVIEWER: frozenset(
        {
            AdvisorySignal.ESSENTIAL_LOAD_AT_RISK,
            AdvisorySignal.POLICY_CONFLICT,
            AdvisorySignal.INPUT_STALE,
        }
    ),
}


class ProviderError(RuntimeError):
    """Base class for explicit provider failures."""


class ProviderDisabledError(ProviderError):
    """The network provider was not explicitly enabled."""


class ProviderConfigurationError(ProviderError):
    """The provider configuration is incomplete or invalid."""


class UnsafeEndpointError(ProviderConfigurationError):
    """The provider URL is not an allowed loopback endpoint."""


class UnsafeDataScopeError(ProviderError):
    """Household/user-scoped context cannot be sent to a model endpoint."""


class ProviderTransportError(ProviderError):
    """The local endpoint could not be reached or its response exceeded limits."""


class ProviderHTTPError(ProviderError):
    """The endpoint returned an unsuccessful HTTP status."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"model endpoint returned HTTP {status_code}")


class ProviderResponseError(ProviderError):
    """The endpoint response was not a valid structured advisory opinion."""


class OpinionProvider(Protocol):
    """Provider interface. Implementations return advice, never actions."""

    def opinion_for(self, role: AdvisorRole, context: AdvisoryContext) -> AgentOpinion:
        """Return one schema-validated opinion for the requested role."""


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    """Settings for the optional OpenAI-compatible local adapter."""

    enabled: bool = False
    model_id: str | None = None
    base_url: str = DEFAULT_BASE_URL
    api_key_env_var: str | None = None
    timeout_seconds: float = 10.0
    max_request_bytes: int = 16_384
    max_response_bytes: int = 65_536
    max_tokens: int = 512

    def __post_init__(self) -> None:
        _validate_loopback_base_url(self.base_url)
        if type(self.enabled) is not bool:
            raise ProviderConfigurationError("enabled must be a boolean")
        if self.enabled and (not isinstance(self.model_id, str) or not self.model_id.strip()):
            raise ProviderConfigurationError("an explicit model_id is required when the provider is enabled")
        if self.model_id is not None:
            if not isinstance(self.model_id, str) or not self.model_id.strip() or len(self.model_id) > 200:
                raise ProviderConfigurationError("model_id must be a non-empty string of at most 200 characters")
            object.__setattr__(self, "model_id", self.model_id.strip())
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ProviderConfigurationError("timeout_seconds must be finite and positive")
        if any(
            type(limit) is not int or limit <= 0
            for limit in (self.max_request_bytes, self.max_response_bytes, self.max_tokens)
        ):
            raise ProviderConfigurationError("request, response, and token limits must be positive")
        if self.api_key_env_var is not None:
            if not isinstance(self.api_key_env_var, str) or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*", self.api_key_env_var
            ):
                raise ProviderConfigurationError("api_key_env_var must be an environment variable name")

    @property
    def completions_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/chat/completions"


def _validate_loopback_base_url(base_url: str) -> None:
    if not isinstance(base_url, str) or not base_url or base_url != base_url.strip():
        raise UnsafeEndpointError("base_url must be a non-empty loopback URL")
    try:
        parsed = urllib.parse.urlsplit(base_url)
        hostname = parsed.hostname
        parsed.port
    except ValueError:
        raise UnsafeEndpointError("base_url is malformed") from None

    if parsed.scheme not in {"http", "https"} or hostname is None:
        raise UnsafeEndpointError("base_url must use HTTP(S) and identify a loopback host")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeEndpointError("credentials must not be embedded in base_url")
    if parsed.query or parsed.fragment or parsed.path.rstrip("/") != "/v1":
        raise UnsafeEndpointError("base_url must end at /v1 and contain no query or fragment")

    if hostname.lower() == "localhost":
        return
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        raise UnsafeEndpointError("only localhost or a loopback IP address is allowed") from None
    if not address.is_loopback:
        raise UnsafeEndpointError("only localhost or a loopback IP address is allowed")


class RuleBasedProvider:
    """Small deterministic provider for offline use and initial integration."""

    def opinion_for(self, role: AdvisorRole, context: AdvisoryContext) -> AgentOpinion:
        if not isinstance(role, AdvisorRole):
            raise ContractValidationError("role must be an AdvisorRole")
        if not isinstance(context, AdvisoryContext):
            raise ContractValidationError("context must be an AdvisoryContext")
        relevant_signals = context.signals.intersection(_ROLE_SIGNALS[role])
        evidence_refs = tuple(
            item.evidence_id for item in context.evidence if item.signal in _ROLE_SIGNALS[role]
        )

        if relevant_signals:
            recommendation = Recommendation.CONCERN
            summary = "Configured evidence signals require attention."
            concerns = tuple(sorted(signal.value for signal in relevant_signals))
        else:
            recommendation = Recommendation.ABSTAIN
            summary = "No role-relevant evidence was supplied."
            concerns = ()

        uncertainty_level = (
            UncertaintyLevel.HIGH
            if role is AdvisorRole.FORECAST_ANALYST
            and AdvisorySignal.FORECAST_UNCERTAIN in context.signals
            else UncertaintyLevel.UNKNOWN
        )
        return AgentOpinion(
            role=role,
            recommendation=recommendation,
            summary=summary,
            evidence_refs=evidence_refs,
            uncertainty=UncertaintyAssessment(
                level=uncertainty_level,
                basis="Rule-based signal review; not a calibrated probability.",
            ),
            dissent=False,
            concerns=concerns,
        )


class StaticMockProvider:
    """Returns prebuilt opinions for offline demonstrations and tests."""

    def __init__(self, opinions: Mapping[AdvisorRole, AgentOpinion]) -> None:
        self._opinions = dict(opinions)
        if set(self._opinions) != set(AdvisorRole):
            raise ContractValidationError("mock provider requires exactly one opinion per advisor role")
        if any(not isinstance(opinion, AgentOpinion) for opinion in self._opinions.values()):
            raise ContractValidationError("mock provider values must be AgentOpinion records")
        if any(opinion.role is not role for role, opinion in self._opinions.items()):
            raise ContractValidationError("mock opinion role does not match its mapping key")

    def opinion_for(self, role: AdvisorRole, context: AdvisoryContext) -> AgentOpinion:
        if not isinstance(context, AdvisoryContext):
            raise ContractValidationError("context must be an AdvisoryContext")
        if role not in self._opinions:
            raise ContractValidationError("mock provider has no opinion for the requested role")
        opinion = self._opinions[role]
        if not set(opinion.evidence_refs).issubset(context.evidence_ids):
            raise ContractValidationError("mock opinion references evidence outside the supplied context")
        return opinion


@dataclass(frozen=True, slots=True)
class TransportResponse:
    status_code: int
    body: bytes

    def __post_init__(self) -> None:
        if type(self.status_code) is not int or not 100 <= self.status_code <= 599:
            raise ProviderTransportError("transport returned an invalid HTTP status code")
        if not isinstance(self.body, bytes):
            raise ProviderTransportError("transport response body must be bytes")


class JsonTransport(Protocol):
    def post(
        self,
        url: str,
        body: bytes,
        headers: Mapping[str, str],
        *,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> TransportResponse:
        """Send one JSON POST without following redirects."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class UrllibJsonTransport:
    """Standard-library transport with proxies and redirects disabled."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    def post(
        self,
        url: str,
        body: bytes,
        headers: Mapping[str, str],
        *,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> TransportResponse:
        request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
        try:
            response = self._opener.open(request, timeout=timeout_seconds)
        except urllib.error.HTTPError as error:
            response = error
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ProviderTransportError("model endpoint request failed") from None

        try:
            with response:
                body_bytes = response.read(max_response_bytes + 1)
                status_code = response.getcode()
        except OSError:
            raise ProviderTransportError("model endpoint response could not be read") from None
        if len(body_bytes) > max_response_bytes:
            raise ProviderTransportError("model endpoint response exceeded the configured limit")
        return TransportResponse(status_code=status_code, body=body_bytes)


class OpenAICompatibleProvider:
    """Opt-in chat-completions adapter restricted to synthetic/public context."""

    def __init__(
        self,
        config: ProviderConfig | None = None,
        *,
        transport: JsonTransport | None = None,
    ) -> None:
        self.config = config or ProviderConfig()
        self._transport = transport if transport is not None else UrllibJsonTransport()

    def opinion_for(self, role: AdvisorRole, context: AdvisoryContext) -> AgentOpinion:
        if not self.config.enabled:
            raise ProviderDisabledError("network provider is disabled")
        if not isinstance(context, AdvisoryContext):
            raise ContractValidationError("context must be an AdvisoryContext")
        if context.data_scope is not DataScope.SYNTHETIC_OR_PUBLIC:
            raise UnsafeDataScopeError("household/user-scoped context cannot be sent to the model endpoint")
        if not isinstance(role, AdvisorRole):
            raise ContractValidationError("role must be an AdvisorRole")
        if self.config.model_id is None:
            raise ProviderConfigurationError("an explicit model_id is required")

        safe_evidence = tuple(
            item for item in context.evidence if item.signal in _ROLE_SIGNALS[role]
        )
        evidence_by_id = {item.evidence_id: item for item in safe_evidence}
        request_ref_to_evidence_id = {
            f"evidence_{secrets.token_urlsafe(12)}": item.evidence_id for item in safe_evidence
        }
        user_payload = {
            "role": role.value,
            "evidence": [
                {
                    "reference": request_ref,
                    "signal": evidence_by_id[evidence_id].signal.value,
                }
                for request_ref, evidence_id in request_ref_to_evidence_id.items()
            ],
        }
        request_payload = {
            "model": self.config.model_id,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Return one JSON advisory opinion using only the supplied role, signals, "
                        "and evidence IDs. Do not authorize trades, prices, payments, or grid/device "
                        "actions. Do not invent evidence. Required fields: schema_version, role, "
                        "recommendation, summary, evidence_refs, uncertainty, dissent, concerns."
                    ),
                },
                {"role": "user", "content": json.dumps(user_payload, separators=(",", ":"), sort_keys=True)},
            ],
            "stream": False,
            "max_tokens": self.config.max_tokens,
            "temperature": 0,
        }
        body = json.dumps(request_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        if len(body) > self.config.max_request_bytes:
            raise ProviderConfigurationError("model request exceeds the configured size limit")

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.api_key_env_var is not None:
            api_key = os.environ.get(self.config.api_key_env_var)
            if not api_key:
                raise ProviderConfigurationError("configured API key environment variable is unavailable")
            headers["Authorization"] = f"Bearer {api_key}"

        response = self._transport.post(
            self.config.completions_url,
            body,
            headers,
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
        )
        if len(response.body) > self.config.max_response_bytes:
            raise ProviderTransportError("model endpoint response exceeded the configured limit")
        if not 200 <= response.status_code < 300:
            raise ProviderHTTPError(response.status_code)
        opinion = self._parse_response(response.body, role, frozenset(request_ref_to_evidence_id))
        return AgentOpinion(
            role=opinion.role,
            recommendation=opinion.recommendation,
            summary=opinion.summary,
            evidence_refs=tuple(
                request_ref_to_evidence_id[request_ref] for request_ref in opinion.evidence_refs
            ),
            uncertainty=opinion.uncertainty,
            dissent=opinion.dissent,
            concerns=opinion.concerns,
            schema_version=opinion.schema_version,
        )

    @staticmethod
    def _parse_response(
        body: bytes,
        expected_role: AdvisorRole,
        allowed_evidence_refs: frozenset[str],
    ) -> AgentOpinion:
        try:
            response = json.loads(body)
            content = response["choices"][0]["message"]["content"]
            opinion_data = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
            raise ProviderResponseError("model endpoint returned an invalid chat-completions response") from None
        try:
            return AgentOpinion.from_mapping(
                opinion_data,
                expected_role=expected_role,
                allowed_evidence_refs=allowed_evidence_refs,
            )
        except ContractValidationError as error:
            raise ProviderResponseError(f"model opinion failed schema validation: {error}") from None
