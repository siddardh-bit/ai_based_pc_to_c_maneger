from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from typing import Callable
from unittest.mock import patch

from ai_layer import (
    SCHEMA_VERSION,
    AdvisoryContext,
    AdvisorySignal,
    AdvisorRole,
    DataScope,
    EvidenceReference,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderConfigurationError,
    ProviderDisabledError,
    ProviderHTTPError,
    ProviderResponseError,
    ProviderTransportError,
    RuleBasedProvider,
    TransportResponse,
    UnsafeDataScopeError,
    UnsafeEndpointError,
)
from ai_layer.providers import _NoRedirectHandler


def make_context(
    *,
    evidence: tuple[EvidenceReference, ...] = (),
    data_scope: DataScope = DataScope.HOUSEHOLD_OR_USER,
) -> AdvisoryContext:
    start = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    return AdvisoryContext(
        run_id="run-synthetic",
        interval_start=start,
        interval_end=start + timedelta(minutes=15),
        snapshot_ref="snapshot-synthetic",
        evidence=evidence,
        data_scope=data_scope,
    )


def valid_opinion_payload() -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "role": AdvisorRole.MARKET_ANALYST.value,
        "recommendation": "concern",
        "summary": "A configured cost signal needs review.",
        "evidence_refs": ["evidence-cost"],
        "uncertainty": {
            "schema_version": SCHEMA_VERSION,
            "level": "moderate",
            "basis": "Synthetic fixture only; not a calibrated probability.",
        },
        "dissent": False,
        "concerns": ["cost_outlier"],
    }


class FakeTransport:
    def __init__(
        self,
        response: TransportResponse | Callable[[bytes], TransportResponse],
    ) -> None:
        self.response = response
        self.calls: list[tuple[str, bytes, dict[str, str]]] = []

    def post(
        self,
        url: str,
        body: bytes,
        headers: dict[str, str],
        *,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> TransportResponse:
        self.calls.append((url, body, dict(headers)))
        if callable(self.response):
            return self.response(body)
        return self.response


def completion_response(opinion: dict[str, object]) -> TransportResponse:
    body = json.dumps(
        {"choices": [{"message": {"content": json.dumps(opinion)}}]}
    ).encode("utf-8")
    return TransportResponse(status_code=200, body=body)


def completion_for_request(request_body: bytes) -> TransportResponse:
    request = json.loads(request_body)
    user_payload = json.loads(request["messages"][1]["content"])
    opinion = valid_opinion_payload()
    opinion["evidence_refs"] = [entry["reference"] for entry in user_payload["evidence"]]
    return completion_response(opinion)


class ProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.context = make_context(
            evidence=(
                EvidenceReference("evidence-cost", AdvisorySignal.COST_OUTLIER),
                EvidenceReference("evidence-stale", AdvisorySignal.INPUT_STALE),
            ),
            data_scope=DataScope.SYNTHETIC_OR_PUBLIC,
        )

    def test_rule_based_provider_is_deterministic_and_offline(self) -> None:
        provider = RuleBasedProvider()
        first = provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)
        second = provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)
        self.assertEqual(first, second)
        self.assertEqual(first.recommendation.value, "concern")
        self.assertEqual(first.evidence_refs, ("evidence-cost",))

    def test_network_provider_is_disabled_by_default_without_transport_call(self) -> None:
        transport = FakeTransport(completion_response(valid_opinion_payload()))
        provider = OpenAICompatibleProvider(transport=transport)
        with self.assertRaises(ProviderDisabledError):
            provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)
        self.assertEqual(transport.calls, [])

    def test_enabled_provider_requires_explicit_model_id(self) -> None:
        with self.assertRaises(ProviderConfigurationError):
            ProviderConfig(enabled=True)
        with self.assertRaises(ProviderConfigurationError):
            ProviderConfig(timeout_seconds="10")  # type: ignore[arg-type]
        with self.assertRaises(ProviderConfigurationError):
            ProviderConfig(max_tokens=True)

    def test_only_loopback_v1_urls_are_accepted(self) -> None:
        ProviderConfig(base_url="http://127.0.0.1:20128/v1")
        ProviderConfig(base_url="http://[::1]:20128/v1/")
        for url in (
            "https://model.example/v1",
            "http://localhost.evil.example/v1",
            "http://user:secret@localhost:20128/v1",
            "http://localhost:20128/v1?redirect=1",
            "http://localhost:20128/v1/chat/completions",
        ):
            with self.subTest(url=url), self.assertRaises(UnsafeEndpointError):
                ProviderConfig(base_url=url)

    def test_provider_rejects_household_context_before_transport(self) -> None:
        transport = FakeTransport(completion_response(valid_opinion_payload()))
        provider = OpenAICompatibleProvider(
            ProviderConfig(enabled=True, model_id="synthetic-test-model"),
            transport=transport,
        )
        household_context = make_context(
            evidence=(EvidenceReference("private-evidence", AdvisorySignal.COST_OUTLIER),)
        )
        with self.assertRaises(UnsafeDataScopeError):
            provider.opinion_for(AdvisorRole.MARKET_ANALYST, household_context)
        self.assertEqual(transport.calls, [])

    def test_openai_provider_sends_only_synthetic_role_signals_and_evidence(self) -> None:
        def fake_completion(request_body: bytes) -> TransportResponse:
            request = json.loads(request_body)
            user_payload = json.loads(request["messages"][1]["content"])
            evidence_ref = user_payload["evidence"][0]["reference"]
            payload = valid_opinion_payload()
            payload["evidence_refs"] = [evidence_ref]
            return completion_response(payload)

        transport = FakeTransport(fake_completion)
        provider = OpenAICompatibleProvider(
            ProviderConfig(enabled=True, model_id="synthetic-test-model"),
            transport=transport,
        )

        opinion = provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)

        self.assertEqual(opinion.role, AdvisorRole.MARKET_ANALYST)
        self.assertEqual(len(transport.calls), 1)
        url, body, headers = transport.calls[0]
        request = json.loads(body)
        user_payload = json.loads(request["messages"][1]["content"])
        self.assertEqual(url, "http://localhost:20128/v1/chat/completions")
        self.assertEqual(request["model"], "synthetic-test-model")
        self.assertEqual(opinion.evidence_refs, ("evidence-cost",))
        self.assertNotIn("run-synthetic", body.decode("utf-8"))
        self.assertNotIn("snapshot-synthetic", body.decode("utf-8"))
        self.assertNotIn("evidence-cost", body.decode("utf-8"))
        self.assertNotIn("evidence-stale", body.decode("utf-8"))
        self.assertEqual(len(user_payload["evidence"]), 1)
        self.assertEqual(user_payload["evidence"][0]["signal"], "cost_outlier")
        self.assertNotEqual(user_payload["evidence"][0]["reference"], "evidence-cost")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertNotIn("Authorization", headers)
        self.assertFalse(request["stream"])

    def test_provider_rejects_non_success_and_invalid_model_output(self) -> None:
        redirecting_transport = FakeTransport(TransportResponse(status_code=302, body=b""))
        provider = OpenAICompatibleProvider(
            ProviderConfig(enabled=True, model_id="synthetic-test-model"),
            transport=redirecting_transport,
        )
        with self.assertRaises(ProviderHTTPError) as error:
            provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)
        self.assertEqual(error.exception.status_code, 302)

        def invalid_response(request_body: bytes) -> TransportResponse:
            del request_body
            unknown_evidence = valid_opinion_payload()
            unknown_evidence["evidence_refs"] = ["not-in-context"]
            return completion_response(unknown_evidence)

        invalid_transport = FakeTransport(invalid_response)
        provider = OpenAICompatibleProvider(
            ProviderConfig(enabled=True, model_id="synthetic-test-model"),
            transport=invalid_transport,
        )
        with self.assertRaises(ProviderResponseError):
            provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)

    def test_missing_auth_environment_variable_fails_before_network(self) -> None:
        env_name = "AI_LAYER_TEST_KEY_SHOULD_NOT_EXIST"
        with patch.dict(os.environ, {env_name: ""}):
            transport = FakeTransport(completion_response(valid_opinion_payload()))
            provider = OpenAICompatibleProvider(
                ProviderConfig(
                    enabled=True,
                    model_id="synthetic-test-model",
                    api_key_env_var=env_name,
                ),
                transport=transport,
            )
            with self.assertRaises(ProviderConfigurationError):
                provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)
            self.assertEqual(transport.calls, [])

    def test_auth_is_read_from_environment_and_not_provider_config(self) -> None:
        env_name = "AI_LAYER_TEST_API_KEY"
        with patch.dict(os.environ, {env_name: "test-secret-value"}):
            transport = FakeTransport(completion_for_request)
            config = ProviderConfig(
                enabled=True,
                model_id="synthetic-test-model",
                api_key_env_var=env_name,
            )
            OpenAICompatibleProvider(config, transport=transport).opinion_for(
                AdvisorRole.MARKET_ANALYST,
                self.context,
            )

        self.assertNotIn("test-secret-value", repr(config))
        self.assertEqual(transport.calls[0][2]["Authorization"], "Bearer test-secret-value")
        self.assertNotIn("test-secret-value", transport.calls[0][1].decode("utf-8"))

    def test_oversized_response_is_rejected_even_for_a_custom_transport(self) -> None:
        large_body = b"x" * 100
        transport = FakeTransport(TransportResponse(status_code=200, body=large_body))
        provider = OpenAICompatibleProvider(
            ProviderConfig(enabled=True, model_id="synthetic-test-model", max_response_bytes=20),
            transport=transport,
        )
        with self.assertRaises(ProviderTransportError):
            provider.opinion_for(AdvisorRole.MARKET_ANALYST, self.context)

    def test_redirect_handler_never_creates_a_redirect_request(self) -> None:
        handler = _NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "http://localhost/"))


if __name__ == "__main__":
    unittest.main()
