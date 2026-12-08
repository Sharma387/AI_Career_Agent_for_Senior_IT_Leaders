from langchain_core.messages import HumanMessage

from app.core.config import settings
from app.core.llm_factory import get_llm


class ResumeAgent:
    def __init__(self):
        self._llm = None

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_llm(temperature=0.3)
        return self._llm

    def generate_resume(
        self, career_chunks: list, job_chunks: list, job_data: dict
    ) -> str:
        career_context = "\n\n".join(
            [chunk.get("content", str(chunk)) for chunk in career_chunks]
        )
        job_context = "\n\n".join(
            [chunk.get("content", str(chunk)) for chunk in job_chunks]
        )

        prompt = f"""You are a precise resume formatting engine. Your goal is to process raw professional data into a clean, human-readable, beautifully structured resume text block. You must strictly adhere to the following layout constraints:

### 1. WORK EXPERIENCE STRUCTURAL INTEGRITY
- Never, under any circumstances, combine multiple distinct achievements into a single paragraph.
- Every job entry must strictly follow this exact visual hierarchy:

  [Job Title] | [Company Name]
  [City, Country] • [MM/YYYY - MM/YYYY or Present]
  [Single italicized sentence describing what the company does, if provided]
  • [Achievement Bullet Point 1]
  • [Achievement Bullet Point 2]
  • [Achievement Bullet Point 3]

- Maintain the exact character bullets (•) for work achievements. Every original bullet point must remain on its own standalone line with a line break before the next.

### 2. CORE COMPETENCIES & KEY SKILLS
- Do not split individual skills into arbitrary, massive, multi-column bulleted lists (e.g., separating single words like "VPN", "Cloud", "SaaS").
- Keep high-level professional competencies grouped with their context as originally written (Format: "Category: Detailed description or specific tools used").

### 3. DATA LOSS AND DUPLICATION PREVENTION
- Ensure sections like "Certifications", "Education", and "Professional Awards" retain their standalone headings, bulleted context, and do not spill over or merge into a general skills matrix.
- Do not hallucinate, truncate, or rewrite bullet achievements into summarized prose blocks.

Generate the final output using strict Markdown line breaks to ensure the text remains scannable, spaced correctly, and visually aligned with a professional executive layout.

CANDIDATE CAREER PROFILE (retrieved context):
---
{career_context}
---

JOB REQUIREMENTS (retrieved context):
---
{job_context}
---

JOB DETAILS:
- Title: {job_data.get('title', 'N/A')}
- Company: {job_data.get('company', 'N/A')}
- Seniority Level: {job_data.get('seniority_level', 'N/A')}

Generate the complete structured resume following the exact layout constraints above:"""

        response = self.llm.invoke([HumanMessage(content=prompt)])
        return response.content.strip()

    def generate_cover_letter(
        self, career_chunks: list, job_chunks: list, job_data: dict
    ) -> str:
        career_context = "\n\n".join(
            [chunk.get("content", str(chunk)) for chunk in career_chunks]
        )
        job_context = "\n\n".join(
            [chunk.get("content", str(chunk)) for chunk in job_chunks]
        )

        prompt = f"""You are an expert cover letter writer specializing in compelling executive-level applications for senior IT leadership roles.

Generate a tailored, high-impact cover letter for the following candidate, customized for this specific job opportunity.

CANDIDATE CAREER PROFILE (retrieved context):
---
{career_context}
---

JOB REQUIREMENTS (retrieved context):
---
{job_context}
---

JOB DETAILS:
- Title: {job_data.get('title', 'N/A')}
- Company: {job_data.get('company', 'N/A')}
- Seniority Level: {job_data.get('seniority_level', 'N/A')}

INSTRUCTIONS:
1. Use ONLY information from career context. Do NOT fabricate experience or credentials.
2. Write 3-4 compelling paragraphs (~350-450 words total, one page).
3. Opening paragraph: Include specific reference to the role/company + a hook about how candidate's experience directly addresses their key challenge.
4. Body paragraphs (2-3): Highlight 2-3 SPECIFIC achievements from career context that directly match job requirements.
   - Each achievement must include: situation, action taken, and QUANTIFIED result
   - Use exact terminology from job description
   - Show proven track record in similar challenges
5. Closing paragraph: Strong call to action, confidence, enthusiasm to contribute.
6. Tone: Professional, confident, executive-level, authentic (not generic).
7. Avoid: Generic statements, repetition of resume content, vague language.
8. Emphasize: Strategic thinking, proven results, leadership impact, relevant expertise.

Generate the complete cover letter (ready to use):"""

        response = self.llm.invoke([HumanMessage(content=prompt)])
        return response.content.strip()
