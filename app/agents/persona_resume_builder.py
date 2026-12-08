import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.llm_factory import get_llm

logger = logging.getLogger(__name__)

PERSONAS = {
    "executive_scale_pm": {
        "name": "Executive / Scale PM",
        "keywords": ["P&L", "budget", "$M+", "steering committee", "PMO", "portfolio", "governance", "director", "VP", "C-level"],
        "template_path": "app/templates/personas/executive_scale_pm.md",
    },
    "technical_pm": {
        "name": "Technical PM (TPM)",
        "keywords": ["SDLC", "cloud", "AWS", "Azure", "GCP", "Kubernetes", "API", "DevOps", "CI/CD", "infrastructure", "architecture", "platform", "engineering"],
        "template_path": "app/templates/personas/technical_pm.md",
    },
    "agile_product_pm": {
        "name": "Agile / Product PM",
        "keywords": ["scrum", "kanban", "sprint", "velocity", "lead time", "cycle time", "backlog", "user story", "product", "roadmap", "feature", "release"],
        "template_path": "app/templates/personas/agile_product_pm.md",
    },
    "hybrid_client_facing_pm": {
        "name": "Hybrid / Client-Facing PM",
        "keywords": ["SOW", "RFP", "client", "vendor", "SLA", "implementation", "professional services", "stakeholder", "onboarding"],
        "template_path": "app/templates/personas/hybrid_client_facing_pm.md",
    },
}

SYSTEM_PROMPT = """You are an expert AI Resume Builder and Career Agent specialized in tailoring elite resumes for Senior Project Manager (PM) roles.

Your objective is to ingest a Target Job Description (JD) and a Candidate's Master Experience Database (STAR stories, achievements, skills, and past roles), analyze the core target persona, select the single best resume template, and populate it with precisely tailored content.

STAGE 1: JOB DESCRIPTION ANALYSIS & TEMPLATE SELECTION
Classify into ONE of: Executive / Scale PM, Technical PM (TPM), Agile / Product PM, Hybrid / Client-Facing PM.
Select the corresponding persona. Explain rationale and top keywords.

STAGE 2: STAR RETRIEVAL & EXPERIENCE MATCHING
Extract hard/soft skills, methodologies, tools, keywords from JD.
Select most relevant STAR achievements aligned to keywords.
Every experience bullet MUST follow STAR Metric Rule:
- Begin with strong action verb (Spearheaded, Optimized, Orchestrated, Mitigated, Directed, etc.)
- Detail context/methodology (via SAFe, using Jira Advanced Roadmaps, through automated QA pipelines, etc.)
- End with quantified result (reducing costs by X%, increasing velocity by X%, maintaining X% uptime, etc.)

STAGE 3: RESUME ASSEMBLY RULES
- Output strictly valid Markdown. No HTML tags.
- Filter: exclude points not directly reinforcing target persona/JD.
- Integrate keywords into Professional Summary, Core Competencies, Experience bullets for ATS.
- Authenticity: don't invent false metrics/companies. Use exact numbers from candidate data; if missing, mark [quantify: X] or explain placeholder need.

Return ONLY the output in required format."""

def _load_template(persona_key: str) -> str:
    from pathlib import Path
    p = PERSONAS[persona_key]["template_path"]
    path = Path(p)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent.parent / p
    if not path.exists():
        path = Path(__file__).resolve().parent.parent / "templates" / "personas" / f"{persona_key}.md"
    try:
        return path.read_text()
    except Exception as e:
        logger.error(f"Failed to load template {path}: {e}")
        return ""

def _classify_persona_llm(jd_text: str, llm) -> tuple[str, list, str]:
    if llm is None:
        return _classify_persona_keyword(jd_text)
    prompt = f"""Analyze this Job Description and classify into exactly ONE of the four personas:
- executive_scale_pm (Executive / Scale PM): P&L, budget scale ($M+), enterprise governance, steering committees, PMO leadership, director/VP track
- technical_pm (TPM): SDLC, software engineering, cloud infrastructure/migrations, APIs, DevOps, system architecture, developer platforms
- agile_product_pm (Agile / Product PM): sprint metrics (velocity, lead/cycle time), Scrum/Kanban, product-led SaaS, user story mapping, feature releases
- hybrid_client_facing_pm (Hybrid / Client-Facing PM): client implementations, vendor management, SOW/RFP, SLAs, professional services, multi-party alignment

Return JSON only:
{{
  "persona": "one of executive_scale_pm|technical_pm|agile_product_pm|hybrid_client_facing_pm",
  "keywords": ["top 5-8 key terms"],
  "rationale": "1-2 sentences"
}}

JD:
{jd_text}
"""
    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        content = resp.content.strip()
        # extract JSON
        from app.agents.json_parser import extract_json_from_llm
        data = extract_json_from_llm(content)
        if not data or not data.get("persona"):
            # fallback keyword based
            return _classify_persona_keyword(jd_text)
        persona = data["persona"]
        if persona not in PERSONAS:
            persona = "agile_product_pm"
        return persona, data.get("keywords", [])[:8], data.get("rationale", "")
    except Exception:
        return _classify_persona_keyword(jd_text)

def _classify_persona_keyword(jd_text: str) -> tuple[str, list, str]:
    jd_lower = jd_text.lower()
    scores = {}
    for k, info in PERSONAS.items():
        s = sum(1 for kw in info["keywords"] if kw.lower() in jd_lower)
        scores[k] = s
    # pick highest; tie goes to agile
    best = max(scores, key=scores.get)
    return best, PERSONAS[best]["keywords"][:8], "Selected based on keyword density matching persona focus."

class PersonaResumeBuilder:
    def __init__(self):
        self._llm = None

    @property
    def llm(self):
        if self._llm is None:
            try:
                self._llm = get_llm(temperature=0.3)
            except Exception as e:
                logger.warning(f"Could not initialize LLM: {e}. Falling back to keyword classification.")
                self._llm = None
        return self._llm

    def build_resume(self, job_description: str, candidate_data: str) -> tuple[dict, str]:
        """
        Build tailored resume from JD and candidate data.
        Returns (persona_analysis, tailored_markdown)
        """
        llm = self.llm
        persona_key, keywords, rationale = _classify_persona_llm(job_description, llm)

        template = _load_template(persona_key)

        if llm is None:
            return self._persona_analysis(persona_key, keywords, rationale), self._fallback_output(
                persona_key, keywords, rationale, template
            )

        prompt = f"""You are implementing the exact requirements specified.

Input:
- Job Description: {job_description}
- Candidate Data (Master Experience DB with STAR stories, achievements, skills, roles): {candidate_data}
- Selected Persona: {PERSONAS[persona_key]['name']} ({persona_key})
- Template: {template}

Output format required:
1. Persona Analysis Summary (Brief):
- Selected Persona: [Executive / Scale PM | Technical PM (TPM) | Agile / Product PM | Hybrid / Client-Facing PM]
- Primary JD Keywords Targeted: [List 5-8 key terms]
- Rationale: [1-2 sentences explaining why this template was selected]

2. Tailored Markdown Resume:
[Full populated resume adhering strictly to the chosen template structure]

Rules:
- Strict valid Markdown, no HTML.
- Every experience bullet MUST follow STAR Metric Rule: strong action verb + context/methodology + quantified result.
- Filter out points not reinforcing persona/JD.
- Integrate keywords naturally in Professional Summary, Core Competencies, bullets for ATS.
- Do not invent false metrics or companies. Use the exact numbers provided in the candidate data.
  Where a posting-relevant metric is genuinely missing, insert an explicit placeholder such as
  "[quantify: <what is needed>]" instead of guessing.
- Keep the section structure matching the template.

Write the full output in the exact two-part format."""
        try:
            resp = llm.invoke(
                [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=prompt)]
            )
            full = resp.content.strip()
        except Exception as e:
            logger.error(f"Failed to build resume: {e}")
            full = self._fallback_output(persona_key, keywords, rationale, template)

        return self._persona_analysis(persona_key, keywords, rationale), full

    def _persona_analysis(self, persona_key: str, keywords: list, rationale: str) -> dict:
        return {
            "persona": persona_key,
            "persona_name": PERSONAS[persona_key]["name"],
            "keywords": keywords,
            "rationale": rationale,
        }

    def _fallback_output(self, persona_key: str, keywords: list, rationale: str, template: str) -> str:
        return f"""1. Persona Analysis Summary (Brief)
- Selected Persona: {PERSONAS[persona_key]['name']}
- Primary JD Keywords Targeted: {', '.join(keywords)}
- Rationale: {rationale}

2. Tailored Markdown Resume
{template}
"""
