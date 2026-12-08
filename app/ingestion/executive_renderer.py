"""
Executive Resume Template Generator and Renderer.

Creates a professionally formatted DOCX resume from structured JSON data.
Uses a predefined template with exact section ordering and typography.
"""

import io
import re
import logging
from pathlib import Path
from datetime import datetime

from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE_PATH = TEMPLATES_DIR / "executive_resume_template.docx"

NAVY = RGBColor(0x1a, 0x52, 0x76)
DARK = RGBColor(0x2d, 0x2d, 0x2d)
GREY = RGBColor(0x77, 0x77, 0x77)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)


# ─── Template Generator ──────────────────────────────────────────────────

def _create_template():
    """Create the base DOCX template with executive resume formatting."""
    doc = Document()

    # ── Page Setup ──────────────────────────────────────────────────────
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)

    # ── Error sentinel ──────────────────────────────────────────────────
    p = doc.add_paragraph()
    run = p.add_run("ERROR: Template not populated correctly")
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)

    doc.save(str(TEMPLATE_PATH))
    logger.info(f"Executive resume template created at {TEMPLATE_PATH}")
    return TEMPLATE_PATH


def ensure_template_exists():
    """Create the template if it doesn't exist."""
    if not TEMPLATE_PATH.exists():
        _create_template()


# ─── Rendering Helpers ──────────────────────────────────────────────────

def _add_section_heading(doc, text):
    """Navy uppercase heading with bottom border line."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(11)
    run.font.color.rgb = NAVY
    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    bot = OxmlElement('w:bottom')
    bot.set(qn('w:val'), 'single')
    bot.set(qn('w:sz'), '6')
    bot.set(qn('w:space'), '1')
    bot.set(qn('w:color'), '1a5276')
    pBdr.append(bot)
    pPr.append(pBdr)
    return p


def _add_name(doc, text):
    """Full name in large bold navy."""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = NAVY


def _add_title(doc, text):
    """Professional title in italic navy."""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    run.font.size = Pt(11)
    run.font.color.rgb = NAVY
    run.italic = True


def _add_contact(doc, parts):
    """Contact line: Location | Phone | Email | LinkedIn."""
    if not parts:
        return
    p = doc.add_paragraph(" | ".join(parts))
    p.paragraph_format.space_after = Pt(8)
    for r in p.runs:
        r.font.size = Pt(9.5)
        r.font.color.rgb = DARK


def _add_summary(doc, text):
    """Professional summary paragraph."""
    if not text:
        return
    # Truncate to 150 words
    words = text.split()
    if len(words) > 150:
        text = " ".join(words[:150])
    _add_section_heading(doc, "Professional Summary")
    p = doc.add_paragraph(text)
    p.paragraph_format.space_after = Pt(4)
    for r in p.runs:
        r.font.size = Pt(10.5)


def _add_skill_category(doc, category, skills):
    """Bold category name followed by comma-separated skills."""
    if not skills:
        return
    items = skills if isinstance(skills, list) else [str(skills)]
    desc = ", ".join(s for s in items if s)
    if not desc:
        return
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(f"{category}: ")
    run.bold = True
    run.font.size = Pt(10.5)
    run = p.add_run(desc)
    run.font.size = Pt(10.5)


def _add_skills_section(doc, skills_data):
    """Key Skills section with bold category format."""
    if not skills_data:
        return
    if isinstance(skills_data, list):
        skills_data = {"Skills": skills_data}
    if not isinstance(skills_data, dict):
        return

    categories = [(cat, lst) for cat, lst in skills_data.items() if lst]
    if not categories:
        return

    _add_section_heading(doc, "Key Skills")
    for cat, skill_list in categories:
        items = skill_list if isinstance(skill_list, list) else [str(skill_list)]
        # Deduplicate skills
        seen = set()
        unique_items = []
        for item in items:
            item_lower = item.lower().strip()
            if item_lower not in seen:
                seen.add(item_lower)
                unique_items.append(item.strip())
        _add_skill_category(doc, cat, unique_items)


def _add_experience_entry(doc, exp):
    """Single work experience entry."""
    company = exp.get("company", "")
    title = exp.get("title", "")
    dates = exp.get("dates", "")
    exp_loc = exp.get("location", "")
    bullets = exp.get("bullets", [])

    # Get raw achievements to show before responsibilities
    achievements = exp.get("achievements", [])
    responsibilities = exp.get("responsibilities", [])
    all_bullets = []

    # Parse achievements - they could be strings or dicts
    for a in achievements:
        if isinstance(a, dict):
            text = a.get("statement", "")
        else:
            text = str(a)
        if text:
            all_bullets.append(text)

    # Add responsibilities after achievements
    for r in responsibilities:
        if r and r not in all_bullets:
            all_bullets.append(r)

    # Use bullets if explicit bullets provided, otherwise use computed ones
    if not all_bullets:
        all_bullets = bullets

    # Strip bullet characters
    stripped = []
    for b in all_bullets:
        b = re.sub(r'^[\s]*[•●○▪▫\-\—\–\►▸▹◆◇★☆■□●»›]+\s*', '', b)
        if b:
            stripped.append(b)

    # Limit to 5 bullets, each 20-35 words
    all_bullets = stripped[:5]

    # Company Name — bold
    if company:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(company)
        run.bold = True
        run.font.size = Pt(11)
        run.font.color.rgb = DARK

    # Job Title — bold
    if title:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(title)
        run.bold = True
        run.font.size = Pt(10.5)

    # Location • Dates — grey
    meta = " • ".join(x for x in [exp_loc, dates] if x)
    if meta:
        p = doc.add_paragraph(meta)
        p.paragraph_format.space_after = Pt(3)
        for r in p.runs:
            r.font.size = Pt(9.5)
            r.font.color.rgb = GREY

    # Achievement bullets
    for bullet in all_bullets:
        if bullet:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.first_line_indent = Cm(-0.3)
            run = p.add_run(f"• {bullet}")
            run.font.size = Pt(10.5)


def _add_education_entry(doc, edu):
    """Single education entry."""
    degree = edu.get("degree", "")
    institution = edu.get("institution", "")
    edu_location = edu.get("location", "")
    year = edu.get("year", "")
    details = edu.get("details", [])

    # Degree — bold
    if degree:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(1)
        run = p.add_run(degree)
        run.bold = True
        run.font.size = Pt(11)

    # Institution
    if institution:
        p = doc.add_paragraph(institution)
        p.paragraph_format.space_after = Pt(1)
        for r in p.runs:
            r.font.size = Pt(10)

    # Location • Dates
    edu_meta = " • ".join(x for x in [edu_location, year] if x)
    if edu_meta:
        p = doc.add_paragraph(edu_meta)
        p.paragraph_format.space_after = Pt(2)
        for r in p.runs:
            r.font.size = Pt(9.5)
            r.font.color.rgb = GREY

    # Details/bullets - only show academic achievements, not technical skills
    academic_details = []
    for detail in details:
        if detail:
            clean = re.sub(r'^[\s]*[•●○▪▫\-\—\–\►▸▹◆◇★☆■□●»›]+\s*', '', detail)
            if clean and _is_academic_achievement(clean):
                academic_details.append(clean)

    for detail in academic_details[:5]:  # Max 5 academic bullets
        if detail:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.first_line_indent = Cm(-0.3)
            run = p.add_run(f"• {detail}")
            run.font.size = Pt(10.5)

def _is_academic_achievement(text: str) -> bool:
    """Check if a text item is an academic achievement (not a technical skill)."""
    if not text:
        return False

    text_lower = text.lower()
    import re as _re

    # Check for technology/skill keywords FIRST - these override academic keywords
    # Use word boundaries to avoid false matches (e.g., "rag" in "average")
    tech_patterns = [
        r'\bgithub\b', r'\bcopilot\b', r'\bclaude\b', r'\bprompt engineering\b',
        r'\bllm\b', r'\brag\b', r'\bvector database\b', r'\bmcp\b',
        r'\bazure devops\b', r'\bjira\b', r'\bcherwell\b', r'\bmicrosoft project\b',
        r'\bmulesoft\b', r'\btalend\b', r'\bclearpass\b', r'\bsitecore\b',
        r'\bwordpress\b', r'\baem\b', r'\badobe experience\b',
        r'\bc#\b', r'\bselenium\b', r'\bas400\b', r'\bnavision\b', r'\bxero\b', r'\bmyob\b',
        r'\bpython\b', r'\bsql\b', r'\brdbms\b', r'\bcrystal reports\b',
        r'\bmicro frontends\b', r'\bmicroservices\b', r'\bservicenow\b',
        r'\benterprise platforms\b', r'\betl\b', r'\bcloud infrastructure\b',
        r'\bdata center\b', r'\bdigital experience\b', r'\bcms\b',
        r'\bai.*emerging\b', r'\benterprise platforms.*devops\b',
        r'\bdata.*etl\b', r'\bcloud.*it\b', r'\bdigital experience.*cms\b',
        r'\bcore software.*engineering\b',
        r'\bit infrastructure\b', r'\bit infrastructure.*security\b',
    ]

    for pattern in tech_patterns:
        if _re.search(pattern, text_lower):
            return False

    # Keywords that indicate academic achievements (use plain substring match)
    academic_keywords = {
        'academic', 'achievement', 'grade', 'gpa', 'coursework', 'curriculum',
        'specialization', 'elective', 'seminar', 'thesis', 'dissertation',
        'capstone', 'research', 'publication', 'presentation',
        'award', 'honor', 'scholarship', 'dean', 'merit', 'distinction',
        'simulation', 'ranking', 'champion', 'competition',
        'practicum', 'internship', 'clinical', 'laboratory', 'workshop',
        'data analytics', 'data visualization',
        'mba', 'degree', 'case study',
        'applied project', 'business strategy',
    }

    for keyword in academic_keywords:
        if keyword in text_lower:
            return True

    return False

    return True

def generate_resume_docx(profile_data: dict, job_data: dict = None) -> bytes:
    """
    Generate a professional executive DOCX resume using the gold standard template.

    Maps JSON fields from the parser into the predefined template structure.
    """
    # Load data from profile
    name = profile_data.get("full_name", "Candidate")
    email = profile_data.get("email", "")
    phone = profile_data.get("phone", "")
    location = profile_data.get("location", "")
    linkedin = profile_data.get("linkedin", "")
    headline = profile_data.get("headline", "")
    summary_text = profile_data.get("summary", "")
    skills_data = profile_data.get("skills", {})
    certifications = profile_data.get("certifications", [])

    # Use v1.0 structured data for experience & education
    v1_schema = profile_data.get("parsedresume_v1") or {}
    v1resume = v1_schema.get("resume", {}) if v1_schema else {}
    v1_exp = v1resume.get("work_experience", [])
    v1_edu = v1resume.get("education", [])

    # Build experience list from v1.0 schema
    experience = []
    for exp in v1_exp:
        achievements = [
            a.get("statement", "") if isinstance(a, dict) else str(a)
            for a in exp.get("achievements", []) if a
        ]
        responsibilities = [r for r in exp.get("responsibilities", []) if r]
        start = exp.get("start_date", "")
        end = exp.get("end_date", "")
        dates = f"{start} – {end}" if (start or end) else ""
        experience.append({
            "company": exp.get("company", ""),
            "title": exp.get("role_title", ""),
            "dates": dates,
            "location": exp.get("location", ""),
            "achievements": achievements,
            "responsibilities": responsibilities,
            "bullets": achievements + responsibilities,
        })

    # Build education list from v1.0 schema
    education = []
    for e in v1_edu:
        education.append({
            "degree": e.get("degree", ""),
            "institution": e.get("institution", ""),
            "location": e.get("location", ""),
            "year": e.get("end_year", e.get("year", "")),
            "details": e.get("details", []),
        })

    # ── Create new document from template ────────────────────────────────
    doc = Document()

    # A4 page setup
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)

    # ══════════════════════════════════════════════════════════════════════
    # SECTION 1: Full Name
    # ══════════════════════════════════════════════════════════════════════
    _add_name(doc, name)

    # SECTION 2: Professional Title
    if headline:
        _add_title(doc, headline)

    # SECTION 3: Contact Information
    contact_parts = [x for x in [location, phone, email, linkedin] if x]
    _add_contact(doc, contact_parts)

    # SECTION 4: Professional Summary
    _add_summary(doc, summary_text)

    # SECTION 5: Key Skills
    _add_skills_section(doc, skills_data)

    # SECTION 6: Work Experience
    if experience:
        _add_section_heading(doc, "Work Experience")
        for exp in experience:
            _add_experience_entry(doc, exp)

    # SECTION 7: Education
    if education:
        _add_section_heading(doc, "Education")
        for edu in education:
            _add_education_entry(doc, edu)

    # SECTION 8: Professional Awards
    raw_text = profile_data.get("resume_text", "")
    if raw_text and ("AWARD" in raw_text.upper() or "RECOGNITION" in raw_text.upper()):
        _add_section_heading(doc, "Professional Awards & Recognition")
        award_pattern = r'(?:●|•|-)\s*(.*?(?:Award|Recognition|Honor|Awarded|Recognized).*?)(?:\n|$)'
        awards = re.findall(award_pattern, raw_text, re.IGNORECASE)
        for award in awards[:5]:
            if award:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(0.5)
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(f"• {award.strip()}")
                run.font.size = Pt(10.5)

    # SECTION 9: Certifications
    if certifications:
        _add_section_heading(doc, "Certifications")
        for cert in certifications:
            cert_name = cert.get("name", "") if isinstance(cert, dict) else str(cert)
            issuer = cert.get("issuer", "") if isinstance(cert, dict) else ""
            text = f"{cert_name} — {issuer}" if issuer else cert_name
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(f"• {text}")
            run.font.size = Pt(10.5)

    # ── Save to buffer ──────────────────────────────────────────────────
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.read()
