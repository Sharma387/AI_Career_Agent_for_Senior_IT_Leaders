"""
Feature Scoring System for Resume Parsing.

Inspired by OpenResume's deterministic approach:
- Each text item gets scored against multiple features simultaneously
- Positive scores support a match, negative scores contradict it
- The item with the highest positive score wins
- Conservative: returns empty if no positive score found

No LLM required - 100% deterministic and fast.
"""

import re
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Feature:
    """A single feature function with its score."""
    name: str
    score: int
    check: Callable[[str], bool]


@dataclass
class FeatureSet:
    """A set of features for extracting a specific attribute."""
    features: list[Feature] = field(default_factory=list)

    def score(self, text: str) -> int:
        """Calculate total score for a text item."""
        total = 0
        for feature in self.features:
            if feature.check(text):
                total += feature.score
        return total


# ─── Common Feature Functions ─────────────────────────────────────────────

def is_bold(text: str) -> bool:
    """Check if text appears bold (heuristic: all uppercase or common patterns)."""
    return text.isupper() and len(text) > 1


def has_at_sign(text: str) -> bool:
    return '@' in text


def has_numbers(text: str) -> bool:
    return bool(re.search(r'\d', text))


def has_parentheses(text: str) -> bool:
    return bool(re.search(r'[()]', text))


def has_comma(text: str) -> bool:
    return ',' in text


def has_slash(text: str) -> bool:
    return '/' in text


def has_four_plus_words(text: str) -> bool:
    return len(text.split()) >= 4


def has_two_plus_words(text: str) -> bool:
    return len(text.split()) >= 2


def matches_only_letters_spaces(text: str) -> bool:
    """Name-like: only letters, spaces, periods, hyphens."""
    return bool(re.match(r'^[a-zA-Z\s.\-]+$', text))


def matches_email(text: str) -> bool:
    return bool(re.search(r'\S+@\S+\.\S+', text))


def matches_phone(text: str) -> bool:
    return bool(re.search(r'\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}', text))


def matches_intl_phone(text: str) -> bool:
    return bool(re.search(r'\+\d{1,3}[\s.-]?\d{1,4}[\s.-]?\d{3,4}[\s.-]?\d{3,4}', text))


def matches_url(text: str) -> bool:
    return bool(re.search(r'https?://\S+|www\.\S+|\S+\.(com|org|net|io|co)', text))


def matches_linkedin(text: str) -> bool:
    return bool(re.search(r'linkedin\.com', text, re.IGNORECASE))


def matches_location(text: str) -> bool:
    """City, State/Country format."""
    return bool(re.search(r'[A-Z][a-zA-Z\s]+,\s*[A-Z]{2,}', text))


def matches_date(text: str) -> bool:
    """Year or date patterns."""
    return bool(re.search(r'\b(?:19|20)\d{2}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b', text, re.IGNORECASE))


def has_bullet_char(text: str) -> bool:
    return bool(re.search(r'^[\s]*[•●○▪▫\-\—\–\►▸▹◆◇★☆■□]', text))


def matches_job_title_keyword(text: str) -> bool:
    """Check if text contains common job title keywords."""
    # More specific title keywords - require the word to be standalone or at start
    title_keywords = {
        'engineer', 'manager', 'director', 'analyst', 'consultant',
        'specialist', 'lead', 'senior', 'junior', 'principal',
        'architect', 'developer', 'programmer', 'designer',
        'administrator', 'coordinator', 'supervisor', 'officer',
        'executive', 'vp', 'cto', 'cio', 'ceo', 'cfo',
    }
    # Also check for compound titles
    compound_titles = [
        'project manager', 'product manager', 'business analyst',
        'data analyst', 'cloud engineer', 'software engineer',
        'systems engineer', 'network engineer', 'security engineer',
        'devops engineer', 'site reliability', 'platform engineer',
    ]
    text_lower = text.lower()
    # Check compound titles first
    for title in compound_titles:
        if title in text_lower:
            return True
    # Check single word titles - but only if they appear to be titles
    # (not just mentioned in a sentence)
    words = text_lower.split()
    for i, word in enumerate(words):
        if word in title_keywords:
            # Check if it's likely a title (not in the middle of a sentence)
            # Title typically appears at start or after a separator
            if i == 0 or (i > 0 and words[i-1] in ['|', '-', '–', '•']):
                return True
    return False


def matches_education_keyword(text: str) -> bool:
    """Check if text contains education-related keywords."""
    edu_keywords = {
        'university', 'college', 'school', 'institute', 'academy',
        'bachelor', 'master', 'phd', 'degree', 'diploma',
        'certificate', 'mba', 'bsc', 'ba', 'msc', 'ma',
        'btech', 'mtech', 'be', 'me',
    }
    text_lower = text.lower()
    return any(kw in text_lower for kw in edu_keywords)


def matches_company_name(text: str) -> bool:
    """Check if text looks like a company name (not a bullet point)."""
    # Company names are typically short (2-5 words) and end with company indicators
    # Bullet points are longer and describe actions
    words = text.split()
    
    # Too long to be a company name (likely a bullet point)
    if len(words) > 6:
        return False
    
    # Must end with a company indicator word
    company_endings = {'inc', 'ltd', 'limited', 'llc', 'corp', 'corporation', 'company',
                       'group', 'technologies', 'systems', 'solutions', 'services',
                       'consulting', 'enterprises', 'global', 'international'}
    
    last_word = words[-1].lower().rstrip('.,;:!')
    if last_word in company_endings:
        return True
    
    # Also check for "Company (Description)" pattern
    if '(' in text and ')' in text:
        return True
    
    return False


def matches_skill_keyword(text: str) -> bool:
    """Check if text looks like a skill/technology."""
    skill_patterns = [
        r'^(?:python|java|javascript|typescript|c\+\+|c#|ruby|go|rust|swift|kotlin)$',
        r'^(?:aws|azure|gcp|docker|kubernetes|jenkins|git|linux|sql|nosql)$',
        r'^(?:react|angular|vue|node|django|flask|spring|rails)$',
        r'^(?:html|css|scss|sass|less)$',
        r'^(?:mysql|postgresql|mongodb|redis|elasticsearch)$',
        r'^(?:agile|scrum|kanban|devops|ci/cd|terraform|ansible)$',
    ]
    text_lower = text.lower().strip()
    return any(re.match(p, text_lower) for p in skill_patterns)


# ─── Feature Sets for Each Attribute ─────────────────────────────────────

NAME_FEATURES = FeatureSet(features=[
    Feature("only_letters_spaces", +3, matches_only_letters_spaces),
    Feature("is_bold", +2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("has_numbers", -4, has_numbers),
    Feature("has_parentheses", -4, has_parentheses),
    Feature("has_comma", -4, has_comma),
    Feature("has_slash", -4, has_slash),
    Feature("has_4plus_words", -2, has_four_plus_words),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
    Feature("matches_url", -4, matches_url),
    Feature("matches_linkedin", -4, matches_linkedin),
    Feature("matches_date", -2, matches_date),
])

EMAIL_FEATURES = FeatureSet(features=[
    Feature("matches_email", +5, matches_email),
    Feature("is_bold", -4, is_bold),
    Feature("is_uppercase", -4, lambda t: t.isupper()),
    Feature("has_parentheses", -4, has_parentheses),
    Feature("has_comma", -4, has_comma),
    Feature("has_slash", -4, has_slash),
    Feature("has_4plus_words", -4, has_four_plus_words),
])

PHONE_FEATURES = FeatureSet(features=[
    Feature("matches_phone", +5, matches_phone),
    Feature("matches_intl_phone", +5, matches_intl_phone),
    Feature("has_letters", -4, lambda t: bool(re.search(r'[a-zA-Z]', t))),
    Feature("has_at", -4, has_at_sign),
    Feature("has_comma", -4, has_comma),
    Feature("has_4plus_words", -4, has_four_plus_words),
])

LOCATION_FEATURES = FeatureSet(features=[
    Feature("matches_location", +5, matches_location),
    Feature("is_bold", -2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("has_parentheses", -4, has_parentheses),
    Feature("has_slash", -4, has_slash),
    Feature("has_4plus_words", -2, has_four_plus_words),
])

URL_FEATURES = FeatureSet(features=[
    Feature("matches_url", +5, matches_url),
    Feature("matches_linkedin", +5, matches_linkedin),
    Feature("is_bold", -2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("has_comma", -4, has_comma),
    Feature("has_4plus_words", -2, has_four_plus_words),
])

SUMMARY_FEATURES = FeatureSet(features=[
    Feature("has_4plus_words", +3, has_four_plus_words),
    Feature("is_bold", -2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("has_parentheses", -4, has_parentheses),
    Feature("matches_location", -2, matches_location),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
])

DATE_FEATURES = FeatureSet(features=[
    Feature("matches_date", +5, matches_date),
    Feature("has_letters", -1, lambda t: bool(re.search(r'[a-zA-Z]{5,}', t))),
    Feature("has_at", -4, has_at_sign),
    Feature("has_4plus_words", -1, has_four_plus_words),
])

COMPANY_FEATURES = FeatureSet(features=[
    Feature("matches_company_name", +3, matches_company_name),
    Feature("is_bold", +2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
    Feature("matches_date", -2, matches_date),
    Feature("has_4plus_words", -2, has_four_plus_words),
])

JOB_TITLE_FEATURES = FeatureSet(features=[
    Feature("matches_job_title", +4, matches_job_title_keyword),
    Feature("is_bold", +2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
    Feature("matches_date", -2, matches_date),
    Feature("has_4plus_words", -2, has_four_plus_words),
])

EDUCATION_KEYWORD_FEATURES = FeatureSet(features=[
    Feature("matches_education", +4, matches_education_keyword),
    Feature("is_bold", +2, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
])

SKILL_FEATURES = FeatureSet(features=[
    Feature("matches_skill", +4, matches_skill_keyword),
    Feature("is_bold", +1, is_bold),
    Feature("has_at", -4, has_at_sign),
    Feature("matches_email", -4, matches_email),
    Feature("matches_phone", -4, matches_phone),
    Feature("matches_date", -2, matches_date),
    Feature("has_4plus_words", -4, has_four_plus_words),
])


# ─── Scoring Functions ────────────────────────────────────────────────────

def get_best_match(texts: list[str], feature_set: FeatureSet, min_score: int = 1) -> str:
    """
    Find the text item with the highest score from a feature set.
    Returns empty string if no item has a positive score.
    """
    if not texts:
        return ""

    best_text = ""
    best_score = min_score - 1  # Start below threshold

    for text in texts:
        score = feature_set.score(text)
        if score > best_score:
            best_score = score
            best_text = text

    return best_text


def score_text(text: str, feature_set: FeatureSet) -> int:
    """Score a single text item against a feature set."""
    return feature_set.score(text)


def extract_profile_from_lines(lines: list[str]) -> dict:
    """
    Extract profile information (name, email, phone, location, url, summary)
    from the first few lines of a resume using feature scoring.
    """
    # Use first 6 lines for profile extraction (typical resume header)
    profile_lines = lines[:6]

    # Score each line for each attribute
    name = get_best_match(profile_lines, NAME_FEATURES)
    email = get_best_match(profile_lines, EMAIL_FEATURES)
    phone = get_best_match(profile_lines, PHONE_FEATURES)
    location = get_best_match(profile_lines, LOCATION_FEATURES)
    url = get_best_match(profile_lines, URL_FEATURES)

    # Summary: look for longer text in first 8 lines
    summary_lines = lines[:8]
    summary = get_best_match(summary_lines, SUMMARY_FEATURES)

    return {
        "name": name,
        "email": email,
        "phone": phone,
        "location": location,
        "url": url,
        "summary": summary,
    }
