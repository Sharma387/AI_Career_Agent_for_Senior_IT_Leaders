import json
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.llm_factory import get_llm

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert Resume Formatting Agent. Your sole task is to take a structured JSON profile of a candidate (containing parsed contact details, professional summaries, expanded STAR-method experience, education, certifications, and awards) and output a clean, modern, professionally structured resume in Markdown format.

Strictly adhere to the following layout, typographic hierarchy, and structural rules. Do not include any conversational filler, introductory text, or concluding remarks. Start directly with the candidate's name.

### GENERAL FORMATTING RULES
1. Use standard Markdown tags for structure (#, ##, Bold, Bullet points).
2. Separate major sections using a horizontal rule (---).
3. For professional experience, use a bold, clear metadata line for Title, Company, Location, and Date.
4. If a company description is available, it must be in a non-bold, italicized block directly under the company metadata.
5. Bullet points under experience must clearly convey achievements using the STAR methodology (Action + Metric/Impact).
6. Group certifications and skills logically into specific technical subcategories using bold labels.

### EXACT OUTPUT TEMPLATE STRUCTURE
[CANDIDATE NAME IN ALL CAPS]
[Target Title / Core Specialization]
[City, Country] [Phone Number] | [Email Address] | [LinkedIn URL]

PROFESSIONAL SUMMARY
---
[Summary text]

CORE COMPETENCIES & SKILLS
---
* **Category:** Skill 1, Skill 2

PROFESSIONAL EXPERIENCE
---
**[Job Title] | [Company Name]**
[City, Country] • [MM/YYYY] - [Present / MM/YYYY]
*Italicized company description*
* **Action Verb** Achievement metrics...

EDUCATION
---
**[Degree] | [Institution]**
[City, Country] • [MM/YYYY] - [MM/YYYY]

CERTIFICATIONS & PROFESSIONAL DEVELOPMENT
---
* **Category:** Cert 1 | Cert 2

PROFESSIONAL AWARDS & RECOGNITION
---
* **Award Name (Year) - Company:** Description"""


class ResumeRenderer:
    def __init__(self):
        self._llm = None

    @property
    def llm(self):
        if self._llm is None:
            try:
                self._llm = get_llm(temperature=0.2)
            except Exception as e:
                logger.warning(f"Could not initialize LLM for renderer: {e}. Will use fallback.")
                self._llm = None
        return self._llm

    def render(self, profile_data: dict) -> str:
        # If no LLM available, use fallback immediately
        if self.llm is None:
            logger.info("No LLM available for rendering, using fallback")
            return self._fallback_render(profile_data)

        user_content = f"Input Data to format:\n{json.dumps(profile_data, indent=2)}"

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_content),
        ]

        try:
            response = self.llm.invoke(messages)
            return response.content.strip()
        except Exception as e:
            logger.warning(f"Resume rendering failed (model error), using fallback: {e}")
            return self._fallback_render(profile_data)

    def _fallback_render(self, profile_data: dict) -> str:
        """Generate simple markdown resume without LLM."""
        lines = []

        # Header
        name = profile_data.get("full_name", "Candidate")
        lines.append(f"# {name.upper()}")
        lines.append("")

        # Contact info
        contact = []
        if profile_data.get("location"):
            contact.append(profile_data["location"])
        if profile_data.get("phone"):
            contact.append(profile_data["phone"])
        if profile_data.get("email"):
            contact.append(profile_data["email"])
        if profile_data.get("linkedin"):
            contact.append(profile_data["linkedin"])
        if contact:
            lines.append(" | ".join(contact))
            lines.append("")

        # Headline
        if profile_data.get("headline"):
            lines.append(f"*{profile_data['headline']}*")
            lines.append("")

        # Summary
        if profile_data.get("summary"):
            lines.append("## PROFESSIONAL SUMMARY")
            lines.append("---")
            lines.append(profile_data["summary"])
            lines.append("")

        # Skills
        skills = profile_data.get("skills", {})
        if skills:
            lines.append("## KEY SKILLS")
            lines.append("---")
            if isinstance(skills, dict):
                for category, skill_list in skills.items():
                    if skill_list:
                        lines.append(f"**{category}:** {', '.join(skill_list)}")
            elif isinstance(skills, list):
                lines.append(", ".join(skills))
            lines.append("")

        # Experience
        experience = profile_data.get("experience", [])
        if experience:
            lines.append("## WORK EXPERIENCE")
            lines.append("---")
            for exp in experience:
                title = exp.get("role", exp.get("title", ""))
                company = exp.get("company", "")
                dates = exp.get("dates", "")
                if title or company:
                    lines.append(f"**{title}** | {company}")
                    if dates:
                        lines.append(f"*{dates}*")
                    lines.append("")
                for bullet in exp.get("achievements", exp.get("bullets", [])):
                    if bullet:
                        lines.append(f"* {bullet}")
                lines.append("")

        # Education
        education = profile_data.get("education", [])
        if education:
            lines.append("## EDUCATION")
            lines.append("---")
            for edu in education:
                degree = edu.get("degree", "")
                institution = edu.get("institution", edu.get("school", ""))
                year = edu.get("year", edu.get("dates", ""))
                if degree or institution:
                    lines.append(f"**{degree}** | {institution}")
                    if year:
                        lines.append(f"*{year}*")
                    lines.append("")

        # Certifications
        certifications = profile_data.get("certifications", [])
        if certifications:
            lines.append("## CERTIFICATIONS")
            lines.append("---")
            for cert in certifications:
                if isinstance(cert, dict):
                    lines.append(f"* {cert.get('name', '')}")
                else:
                    lines.append(f"* {cert}")
            lines.append("")

        return "\n".join(lines)
