"""
Deterministic Resume Parser using Feature Scoring.

Inspired by OpenResume's approach:
- 100% deterministic, no LLM required
- Feature scoring for competitive extraction
- Section detection via uppercase/bold heuristic
- Fast and consistent results

This parser works on raw text extracted from PDF/DOCX.
"""

import re
import logging
from dataclasses import dataclass, field

from app.ingestion.feature_scorer import (
    FeatureSet, Feature, get_best_match,
    NAME_FEATURES, EMAIL_FEATURES, PHONE_FEATURES,
    LOCATION_FEATURES, URL_FEATURES, SUMMARY_FEATURES,
    DATE_FEATURES, COMPANY_FEATURES, JOB_TITLE_FEATURES,
    EDUCATION_KEYWORD_FEATURES, SKILL_FEATURES,
    is_bold, has_at_sign, has_numbers, matches_date,
    matches_job_title_keyword, matches_education_keyword,
    matches_company_name, has_bullet_char,
)

logger = logging.getLogger(__name__)


# ─── Section Detection ────────────────────────────────────────────────────

# Common section headers in resumes
SECTION_KEYWORDS = {
    "profile": ["profile", "about", "objective", "summary", "personal"],
    "experience": ["experience", "work", "employment", "career", "professional"],
    "education": ["education", "academic", "qualification", "degree"],
    "skills": ["skills", "competencies", "technologies", "expertise", "proficiencies"],
    "projects": ["projects", "portfolio", "key projects"],
    "certifications": ["certifications", "licenses", "credentials", "awards"],
    "languages": ["languages", "language proficiency"],
    "interests": ["interests", "hobbies", "activities"],
}


def is_section_header(line: str) -> bool:
    """
    Detect if a line is a section header.
    Primary heuristic: Single text item that is both bold AND all uppercase.
    Fallback: Keyword match with constraints.
    """
    stripped = line.strip()
    if not stripped:
        return False

    # Primary heuristic: Bold + Uppercase
    # In plain text, we approximate "bold" as all uppercase
    words = stripped.split()
    if len(words) <= 3 and stripped.isupper() and len(stripped) > 2:
        # Check if it's a known section header
        lower = stripped.lower()
        for section, keywords in SECTION_KEYWORDS.items():
            if any(kw in lower for kw in keywords):
                return True
        # Also accept if it's all caps and short (likely a header)
        if len(words) <= 2:
            return True

    # Fallback: Keyword match with constraints
    lower = stripped.lower()
    for section, keywords in SECTION_KEYWORDS.items():
        for kw in keywords:
            if kw in lower:
                # Must be short (1-3 words) and start with capital
                if len(words) <= 3 and stripped[0].isupper():
                    return True

    return False


def get_section_type(line: str) -> str | None:
    """Determine the section type from a header line."""
    lower = line.strip().lower()
    for section, keywords in SECTION_KEYWORDS.items():
        for kw in keywords:
            if kw in lower:
                return section
    return None


# ─── Line Grouping ────────────────────────────────────────────────────────

@dataclass
class LineGroup:
    """A group of text lines belonging to the same logical section."""
    section_type: str
    lines: list[str] = field(default_factory=list)


def group_lines_into_sections(lines: list[str]) -> list[LineGroup]:
    """
    Group lines into sections based on section headers.
    The first group (before any header) is 'profile'.
    """
    groups = []
    current_section = "profile"
    current_lines = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        if is_section_header(stripped):
            # Save current group
            if current_lines:
                groups.append(LineGroup(section_type=current_section, lines=current_lines))
            # Start new section
            current_section = get_section_type(stripped) or "other"
            current_lines = []
        else:
            current_lines.append(stripped)

    # Save last group
    if current_lines:
        groups.append(LineGroup(section_type=current_section, lines=current_lines))

    return groups


# ─── Work Experience Extraction ───────────────────────────────────────────

@dataclass
class WorkExperience:
    company: str = ""
    title: str = ""
    dates: str = ""
    location: str = ""
    bullets: list[str] = field(default_factory=list)


def extract_work_experience(lines: list[str]) -> list[WorkExperience]:
    """Extract work experience entries from section lines."""
    if not lines:
        return []

    experiences = []
    current_exp = None

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # ALWAYS check pipe-separated format first: "Title | Company"
        # This is the most reliable indicator of a job header
        if '|' in stripped:
            parts = [p.strip() for p in stripped.split('|')]
            if len(parts) >= 2:
                title_part = parts[0]
                company_part = parts[1]

                # Check if this looks like a job header (title or company has positive score)
                has_title = JOB_TITLE_FEATURES.score(title_part) > 0
                has_company = COMPANY_FEATURES.score(company_part) > 0 or matches_company_name(company_part)

                if has_title or has_company:
                    if current_exp and (current_exp.company or current_exp.title):
                        experiences.append(current_exp)
                    current_exp = WorkExperience()
                    current_exp.title = title_part
                    current_exp.company = company_part
                    continue

        # Score this line
        company_score = COMPANY_FEATURES.score(stripped)
        title_score = JOB_TITLE_FEATURES.score(stripped)
        date_score = DATE_FEATURES.score(stripped)
        location_score = LOCATION_FEATURES.score(stripped)

        has_date = date_score > 0

        # Check if this is a date/location line
        is_date_location_line = has_date or (location_score > 0 and bool(re.search(r'\d{4}', stripped)))

        if is_date_location_line and current_exp:
            # Update current entry with date/location info
            if has_date and not current_exp.dates:
                current_exp.dates = stripped
            elif location_score > 0 and not current_exp.location:
                current_exp.location = stripped
            continue

        # Check if this is a standalone job title line (without pipe)
        has_title = title_score > 0
        has_company = company_score > 0
        is_likely_job_header = (has_title or has_company) and not has_bullet_char(stripped)

        if is_likely_job_header:
            if current_exp and (current_exp.company or current_exp.title):
                experiences.append(current_exp)
            current_exp = WorkExperience()
            if has_title:
                current_exp.title = stripped
            elif has_company:
                current_exp.company = stripped

        elif current_exp and len(stripped) > 10:
            # Bullet point
            bullet = re.sub(r'^[\s]*[•●○▪▫\-\—\–\►▸▹◆◇★☆■□●»›]+\s*', '', stripped)
            if bullet:
                current_exp.bullets.append(bullet)

    if current_exp and (current_exp.company or current_exp.title):
        experiences.append(current_exp)

    return experiences


# ─── Education Extraction ─────────────────────────────────────────────────

@dataclass
class Education:
    school: str = ""
    degree: str = ""
    dates: str = ""
    details: list[str] = field(default_factory=list)


def extract_education(lines: list[str]) -> list[Education]:
    """Extract education entries from section lines."""
    if not lines:
        return []

    educations = []
    current_edu = None

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # Skip bullet points (they're details, not education entries)
        if has_bullet_char(stripped):
            if current_edu:
                # Add as detail to current education
                detail = re.sub(r'^[\s]*[•●○▪▫\-\—\–\►▸▹◆◇★☆■□●»›]+\s*', '', stripped)
                if detail:
                    current_edu.details.append(detail)
            continue

        # Handle pipe-separated format: "Degree | Institution"
        if '|' in stripped:
            parts = [p.strip() for p in stripped.split('|')]
            if len(parts) >= 2:
                degree_part = parts[0]
                school_part = parts[1]

                # Check if this looks like education
                has_degree = any(kw in degree_part.lower() for kw in ['bachelor', 'master', 'mba', 'phd', 'degree', 'diploma'])
                has_school = matches_education_keyword(school_part)

                if has_degree or has_school:
                    if current_edu and (current_edu.school or current_edu.degree):
                        educations.append(current_edu)
                    current_edu = Education()
                    current_edu.degree = degree_part
                    current_edu.school = school_part
                    continue

        # Score this line
        edu_score = EDUCATION_KEYWORD_FEATURES.score(stripped)
        date_score = DATE_FEATURES.score(stripped)

        if edu_score > 0:
            # This looks like a school or degree
            if current_edu and (current_edu.school or current_edu.degree):
                educations.append(current_edu)
            current_edu = Education()

            if matches_education_keyword(stripped):
                current_edu.school = stripped
            else:
                current_edu.degree = stripped

        elif current_edu:
            if date_score > 0:
                current_edu.dates = stripped
            elif len(stripped) > 5:
                current_edu.details.append(stripped)

    if current_edu and (current_edu.school or current_edu.degree):
        educations.append(current_edu)

    return educations


# ─── Skills Extraction ────────────────────────────────────────────────────

def extract_skills(lines: list[str]) -> list[str]:
    """Extract skills from section lines."""
    skills = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # Split by common delimiters
        parts = re.split(r'[,;|•●○▪▫\-\—\–]', stripped)
        for part in parts:
            part = part.strip()
            if part and len(part) < 50:  # Skills are typically short
                skills.append(part)

    return skills


# ─── Main Parser ──────────────────────────────────────────────────────────

@dataclass
class ParsedResume:
    """Structured resume data from deterministic parsing."""
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin: str = ""
    github: str = ""
    url: str = ""
    headline: str = ""
    summary: str = ""
    experience: list[WorkExperience] = field(default_factory=list)
    education: list[Education] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    certifications: list[str] = field(default_factory=list)


def parse_resume_deterministic(raw_text: str) -> ParsedResume:
    """
    Parse resume text deterministically using feature scoring.
    No LLM required - 100% rule-based.
    """
    if not raw_text or not raw_text.strip():
        return ParsedResume()

    # Clean and split into lines
    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]

    # Extract profile from first 6 lines
    profile = _extract_profile(lines)

    # Group remaining lines into sections
    groups = group_lines_into_sections(lines)

    # Process each section
    experience = []
    education = []
    skills = []
    certifications = []
    summary = profile.get("summary", "")

    for group in groups:
        if group.section_type == "experience":
            experience = extract_work_experience(group.lines)
        elif group.section_type == "education":
            education = extract_education(group.lines)
        elif group.section_type == "skills":
            skills = extract_skills(group.lines)
        elif group.section_type == "certifications":
            certifications = [l.strip() for l in group.lines if l.strip()]
        elif group.section_type == "profile":
            # Use profile section for summary if found
            if group.lines:
                summary_text = " ".join(group.lines)
                if len(summary_text) > 30:
                    summary = summary_text

    return ParsedResume(
        name=profile.get("name", ""),
        email=profile.get("email", ""),
        phone=profile.get("phone", ""),
        location=profile.get("location", ""),
        linkedin=profile.get("linkedin", ""),
        github=profile.get("github", ""),
        url=profile.get("url", ""),
        headline=profile.get("headline", ""),
        summary=summary,
        experience=experience,
        education=education,
        skills=skills,
        certifications=certifications,
    )


def _extract_profile(lines: list[str]) -> dict:
    """Extract profile information using feature scoring."""
    # Use first 6 lines for profile extraction
    profile_lines = lines[:6]

    # First, try to extract from pipe-separated header line
    # Format: "NAME Title City, Country | Phone | Email | LinkedIn"
    for line in profile_lines:
        if '|' in line:
            parts = [p.strip() for p in line.split('|')]
            # The name is typically the first part, before any title
            first_part = parts[0]
            # Extract name: first 2-4 words before title keywords
            name_words = []
            title_keywords = {'senior', 'lead', 'principal', 'director', 'manager',
                            'engineer', 'analyst', 'specialist', 'consultant',
                            'architect', 'project', 'product', 'it', 'infrastructure'}
            for word in first_part.split():
                if word.lower() in title_keywords or not word.isalpha():
                    break
                name_words.append(word)
                if len(name_words) >= 4:
                    break

            if name_words:
                name = ' '.join(name_words)
            else:
                name = get_best_match(profile_lines, NAME_FEATURES)

            # Extract email, phone, LinkedIn from parts
            email = ""
            phone = ""
            linkedin = ""
            location = ""

            for part in parts[1:]:  # Skip first part (name/title)
                part = part.strip()
                if '@' in part and not email:
                    email = part
                elif any(c.isdigit() for c in part) and not phone:
                    # Phone: has digits and possibly +, -, (, )
                    if any(c in part for c in ['+', '-', '(', ')']) or len(part.replace(' ', '').replace('-', '')) >= 7:
                        phone = part
                elif 'linkedin.com' in part.lower():
                    linkedin = part
                elif not location and len(part) > 2:
                    # Could be location
                    if re.match(r'^[A-Z][a-zA-Z\s]+,\s*[A-Z]', part):
                        location = part

            # Get summary from later lines
            summary = ""
            for line in profile_lines[1:8]:
                if len(line) > 50 and not any(c in line for c in ['@', '|']):
                    summary = line
                    break

            return {
                "name": name,
                "email": email,
                "phone": phone,
                "location": location,
                "url": linkedin,
                "linkedin": linkedin,
                "github": "",
                "headline": "",
                "summary": summary,
            }

    # Fallback: Use feature scoring on individual lines
    name = get_best_match(profile_lines, NAME_FEATURES)
    email = get_best_match(profile_lines, EMAIL_FEATURES)
    phone = get_best_match(profile_lines, PHONE_FEATURES)
    location = get_best_match(profile_lines, LOCATION_FEATURES)
    url = get_best_match(profile_lines, URL_FEATURES)

    # Extract LinkedIn and GitHub from URL
    linkedin = ""
    github = ""
    if url:
        if "linkedin.com" in url.lower():
            linkedin = url
        elif "github.com" in url.lower():
            github = url

    # Also search for LinkedIn/GitHub in all profile lines
    for line in profile_lines:
        if "linkedin.com" in line.lower() and not linkedin:
            linkedin = line
        if "github.com" in line.lower() and not github:
            github = line

    # Summary: look for longer text in first 8 lines
    summary_lines = lines[:8]
    summary = get_best_match(summary_lines, SUMMARY_FEATURES)

    # Headline: look for a line with job title keywords after name
    headline = ""
    for line in profile_lines[1:4]:  # Skip first line (name)
        if matches_job_title_keyword(line) and len(line.split()) <= 6:
            headline = line
            break

    return {
        "name": name,
        "email": email,
        "phone": phone,
        "location": location,
        "url": url,
        "linkedin": linkedin,
        "github": github,
        "headline": headline,
        "summary": summary,
    }


def parsed_resume_to_dict(parsed: ParsedResume) -> dict:
    """Convert ParsedResume to flat dict for backward compatibility."""
    return {
        "full_name": parsed.name,
        "email": parsed.email,
        "phone": parsed.phone,
        "location": parsed.location,
        "linkedin": parsed.linkedin,
        "github": parsed.github,
        "headline": parsed.headline,
        "summary": parsed.summary,
        "experience": [
            {
                "company": exp.company,
                "role": exp.title,
                "title": exp.title,
                "dates": exp.dates,
                "location": exp.location,
                "achievements": exp.bullets,
                "bullets": exp.bullets,
            }
            for exp in parsed.experience
        ],
        "education": [
            {
                "school": edu.school,
                "institution": edu.school,
                "degree": edu.degree,
                "dates": edu.dates,
                "year": edu.dates,
                "details": edu.details,
            }
            for edu in parsed.education
        ],
        "skills": parsed.skills,
        "certifications": parsed.certifications,
        "languages": [],
        "interests": [],
        "years_experience": None,
        "seniority_level": "",
    }
