from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.persona_resume_builder import (
    PERSONAS,
    PersonaResumeBuilder,
    _classify_persona_keyword,
    _load_template,
)
from app.api.auth import get_current_user
from app.main import app


def _llm_response(content):
    resp = MagicMock()
    resp.content = content
    return resp


def _mock_user():
    user = MagicMock()
    user.id = 1
    user.email = "test@example.com"
    user.is_active = True
    return user


class TestPersonaClassification:
    def test_technical_jd_selects_tpm(self):
        jd = "Senior TPM needed. Kubernetes, AWS cloud migrations, DevOps, CI/CD pipelines, microservices, SDLC."
        persona, keywords, rationale = _classify_persona_keyword(jd)
        assert persona == "technical_pm"
        assert keywords
        assert rationale

    def test_client_facing_jd_selects_hybrid(self):
        jd = (
            "Professional services PM to lead client implementations, manage SOW and RFP execution, "
            "vendor management, SLAs and multi-party stakeholder alignment."
        )
        persona, _, _ = _classify_persona_keyword(jd)
        assert persona == "hybrid_client_facing_pm"

    def test_agile_jd_selects_agile_product(self):
        jd = "Scrum Master / PM for SaaS product. Sprint velocity, cycle time, backlog, user story mapping, roadmap."
        persona, _, _ = _classify_persona_keyword(jd)
        assert persona == "agile_product_pm"

    def test_executive_jd_selects_executive_scale(self):
        jd = (
            "Enterprise PMO leader owning P&L and a $50M budget, chairing steering committee, "
            "portfolio governance, director/VP track."
        )
        persona, _, _ = _classify_persona_keyword(jd)
        assert persona == "executive_scale_pm"


class TestTemplateLoading:
    @pytest.mark.parametrize("persona_key", list(PERSONAS.keys()))
    def test_each_template_loads(self, persona_key):
        template = _load_template(persona_key)
        assert template
        assert "# [Full Name]" in template

    def test_every_persona_has_template_on_disk(self):
        for key in PERSONAS:
            assert _load_template(key), f"Missing template for {key}"


class TestPersonaResumeBuilder:
    def test_build_resume_with_mock_llm(self):
        builder = PersonaResumeBuilder()
        builder._llm = MagicMock()
        builder._llm.invoke.side_effect = [
            _llm_response('{"persona": "technical_pm", "keywords": ["AWS", "Kubernetes"], "rationale": "Technical focus."}'),
            _llm_response(
                "1. Persona Analysis Summary (Brief)\n- Selected Persona: Technical PM (TPM)\n\n"
                "2. Tailored Markdown Resume\n# Jane Doe\n\n## Professional Experience\n"
                "- Spearheaded X via Y, reducing Z by 20%."
            ),
        ]

        analysis, result = builder.build_resume("TPM role with AWS", "Jane Doe, led cloud program")

        assert analysis["persona"] == "technical_pm"
        assert analysis["persona_name"] == "Technical PM (TPM)"
        assert "Selected Persona" in result
        assert "Spearheaded" in result

    def test_build_resume_falls_back_when_no_llm(self):
        builder = PersonaResumeBuilder()
        with patch("app.agents.persona_resume_builder.get_llm", side_effect=ValueError("no llm")):
            analysis, result = builder.build_resume(
                "Client implementation PM managing SOW, RFP and SLA delivery", "Candidate data"
            )

        assert analysis["persona"] == "hybrid_client_facing_pm"
        assert "Selected Persona" in result
        assert "# [Full Name]" in result

    def test_build_resume_falls_back_when_invoke_fails(self):
        builder = PersonaResumeBuilder()
        builder._llm = MagicMock()
        builder._llm.invoke.side_effect = [
            _llm_response('{"persona": "agile_product_pm", "keywords": ["scrum"], "rationale": "Agile."}'),
            RuntimeError("model blew up"),
        ]

        analysis, result = builder.build_resume("Scrum product role", "Candidate data")

        assert analysis["persona"] == "agile_product_pm"
        assert "# [Full Name]" in result


@pytest.fixture
async def api_client():
    async def override_auth():
        return _mock_user()

    app.dependency_overrides[get_current_user] = override_auth
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_tailor_resume_endpoint_with_candidate_data(api_client: AsyncClient):
    with patch("app.api.routes.PersonaResumeBuilder") as mock_cls:
        instance = mock_cls.return_value
        instance.build_resume.return_value = (
            {"persona": "technical_pm", "persona_name": "Technical PM (TPM)", "keywords": ["AWS"], "rationale": "r"},
            "1. Persona Analysis Summary (Brief)\n\n2. Tailored Markdown Resume\n# Jane",
        )
        resp = await api_client.post(
            "/api/resume/tailor",
            json={"job_description": "TPM with AWS", "candidate_data": "Jane Doe, cloud PM"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["persona_analysis"]["persona"] == "technical_pm"
    assert "Tailored" in data["tailored_resume_markdown"]


@pytest.mark.asyncio
async def test_tailor_resume_endpoint_requires_input(api_client: AsyncClient):
    resp = await api_client.post("/api/resume/tailor", json={"job_description": "Some JD"})
    assert resp.status_code == 400
