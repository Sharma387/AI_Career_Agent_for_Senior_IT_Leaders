"""
Resume parser with progress logging.

Supports multiple parsing modes:
- Deterministic: Feature scoring system (no LLM, fast & accurate)
- LLM-based: Chunked extraction using configurable models (Ollama, Omniroute, Anthropic, etc.)

Includes real-time chunk progress logging and request timing.
"""

import json
import logging
import re
import time
from datetime import datetime

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.json_parser import extract_json_from_llm

logger = logging.getLogger(__name__)

# ─── PASS 1 PROMPT: Fast extraction ──────────────────────────────────────────
EXTRACT_PROMPT = """You are a resume data extractor. READ the resume text and extract information into JSON.

The resume text may contain "--- RIGHT COLUMN ---" (two-column layout):
- Before marker = left column (work experience, career history)
- After marker = right column (skills, certifications, education, interests)
Extract ALL data from BOTH columns.

OUTPUT: Return ONLY a JSON object. No markdown. No code blocks. Start with { end with }.

Use this structure and REPLACE the placeholder values with ACTUAL data from the resume text:

{"schema_version":"1.0","resume":{"personal_info":{"full_name":"<full name from resume>","preferred_name":null,"headline":"<job title/headline>","email":"<email address>","phone":"<phone number>","location":{"city":"<city>","state":"<state or null>","country":"<country>"},"linkedin":"<linkedin url or null>","github":"<github url or null>","portfolio":"<personal website or portfolio url or null>"},"professional_summary":{"summary_text":"<summary paragraph>","years_experience":<number or null>,"seniority_level":"<senior/mid/etc>","industries":["<industry1>"]},"core_skills":{"technical_skills":["<tech skill 1>","<tech skill 2>"],"functional_skills":["<functional skill>"],"tools_platforms":["<tool 1>","<tool 2>"],"methodologies":["<method 1>"],"domains":["<domain 1>"]},"work_experience":[{"company":"<company name>","company_industry":"<what this company does>","role_title":"<job title>","employment_type":"full-time","location":"<city, country>","start_date":"<MM/YYYY>","end_date":"<MM/YYYY or Present>","responsibilities":["<responsibility 1>","<responsibility 2>"],"achievements":[{"statement":"<achievement>","impact_metrics":{"type":"","value":"","unit":""}}],"tech_stack":["<technology used>"]}],"projects":[{"project_name":"<name>","description":"<description>","role":"<your role>","technologies":["<tech>"],"outcomes":["<outcome>"]}],"education":[{"institution":"<university name>","degree":"<degree name>","field_of_study":"<field>","end_year":"<YYYY>"}],"certifications":[{"name":"<certification name>","issuing_body":"<issuer>"}],"languages":[{"language":"<language>","proficiency":"native"}],"ats_metadata":{"keywords":["<keyword1>","<keyword2>"]}}}

IMPORTANT: Replace ALL placeholder values like <full name from resume> with actual content. Do NOT output this template as-is.
/no_think"""


def chunk_resume(raw_text: str, max_chunk_size: int = 4000) -> list[str]:
    """Split resume into chunks at paragraph boundaries."""
    if not raw_text or not raw_text.strip():
        return []

    paragraphs = re.split(r'\n\s*\n', raw_text)
    paragraphs = [p.strip() for p in paragraphs if p.strip()]

    if not paragraphs:
        return [raw_text.strip()] if raw_text.strip() else []

    chunks = []
    current_chunk = []
    current_size = 0

    for paragraph in paragraphs:
        para_size = len(paragraph)
        if para_size > max_chunk_size:
            if current_chunk:
                chunks.append("\n\n".join(current_chunk))
                current_chunk = []
                current_size = 0
            chunks.append(paragraph[:max_chunk_size])
            continue
        if current_size + para_size + 2 > max_chunk_size and current_chunk:
            chunks.append("\n\n".join(current_chunk))
            current_chunk = []
            current_size = 0
        current_chunk.append(paragraph)
        current_size += para_size + 2

    if current_chunk:
        chunks.append("\n\n".join(current_chunk))

    return chunks


def parse_chunk_fast(chunk: str, chunk_index: int, total_chunks: int, model: str | None = None, api_key: str | None = None) -> dict:
    """Parse a single chunk using the specified model (or default FAST model) with timing and debug output."""
    start = time.time()
    logger.info(f"⏳ Chunk {chunk_index + 1}/{total_chunks}: Starting parse ({len(chunk)} chars)...")

    try:
        from app.core.config import settings

        # Determine which LLM to use based on model parameter
        if model and model.startswith("openai:") and api_key:
            from langchain_openai import ChatOpenAI
            model_name = model.split(":", 1)[1]
            llm = ChatOpenAI(model=model_name, api_key=api_key, temperature=0)
        elif model and model.startswith("anthropic:") and api_key:
            from langchain_anthropic import ChatAnthropic
            model_name = model.split(":", 1)[1]
            llm = ChatAnthropic(model=model_name, api_key=api_key, temperature=0)
        elif model and model.startswith("omniroute:"):
            # Omniroute model: omniroute:<model_id> (e.g., omniroute:aug/claude-sonnet-4.6)
            from langchain_openai import ChatOpenAI
            model_name = model.split(":", 1)[1]
            llm = ChatOpenAI(
                model=model_name,
                base_url=settings.OMNIROUTE_BASE_URL,
                api_key=settings.OMNIROUTE_API_KEY or "not-needed",
                temperature=0,
            )
        else:
            # Default: local Ollama
            from langchain_ollama import ChatOllama
            ollama_model = model.split(":", 1)[1] if model and model.startswith("ollama:") else settings.OLLAMA_MODEL
            llm = ChatOllama(
                model=ollama_model,
                base_url=settings.OLLAMA_BASE_URL,
                temperature=0,
                num_predict=16000,
                num_ctx=32768,
            )

        response = llm.invoke([
            SystemMessage(content=EXTRACT_PROMPT),
            HumanMessage(content=chunk)
        ])

        elapsed = time.time() - start
        content = response.content.strip()

        # DEBUG: Print raw LLM output
        logger.info(f"📝 Chunk {chunk_index + 1} RAW OUTPUT ({len(content)} chars):")
        logger.info(f"   First 200: {content[:200]}")
        logger.info(f"   Last 100: {content[-100:]}")

        result = extract_json_from_llm(content)

        if result is None:
            # EXTRA DEBUG: Write full response to file for inspection
            debug_file = f"/tmp/chunk_{chunk_index + 1}_response.txt"
            with open(debug_file, "w") as f:
                f.write(content)
            logger.warning(f"⚠️  Chunk {chunk_index + 1}/{total_chunks}: Unparseable ({elapsed:.1f}s) — saved to {debug_file}")
            return {}

        # Detect "empty template" response — model copied the schema instead of filling it
        resume_data = result.get("resume", result)
        pi = resume_data.get("personal_info", {})
        if isinstance(pi, dict) and not pi.get("full_name") and not pi.get("email") and not pi.get("phone"):
            we = resume_data.get("work_experience", [])
            if not we or (len(we) == 1 and not we[0].get("company")):
                logger.warning(f"⚠️  Chunk {chunk_index + 1}/{total_chunks}: Model returned EMPTY TEMPLATE ({elapsed:.1f}s) — retrying with explicit instruction")
                # Retry once with a more direct prompt
                retry_prompt = f"Extract the following resume text into JSON. The person's name, email, phone, work history, and skills MUST be populated from the text below.\n\nResume text:\n{chunk[:2000]}"
                retry_response = llm.invoke([HumanMessage(content=retry_prompt)])
                retry_result = extract_json_from_llm(retry_response.content.strip())
                if retry_result:
                    retry_pi = retry_result.get("resume", retry_result).get("personal_info", {})
                    if retry_pi.get("full_name") or retry_pi.get("email"):
                        logger.info(f"✓  Chunk {chunk_index + 1}: Retry succeeded")
                        return retry_result
                # If retry also empty, return empty
                debug_file = f"/tmp/chunk_{chunk_index + 1}_empty_template.txt"
                with open(debug_file, "w") as f:
                    f.write(f"ORIGINAL:\n{content}\n\nRETRY:\n{retry_response.content if 'retry_response' in dir() else 'N/A'}")
                logger.warning(f"⚠️  Chunk {chunk_index + 1}: Empty template persisted — debug at {debug_file}")
                return {}

        # Also retry if personal_info is missing but other data was extracted
        # (partial extraction case: LLM got work experience but missed name/email)
        if isinstance(pi, dict) and not pi.get("full_name") and not pi.get("email"):
            we = resume_data.get("work_experience", [])
            if we and any(exp.get("company") for exp in we if isinstance(exp, dict)):
                logger.warning(f"⚠️  Chunk {chunk_index + 1}/{total_chunks}: Partial extraction — missing personal info, retrying")
                retry_prompt = f"Extract ONLY the personal info (name, email, phone, location) from this resume text. Return JSON with personal_info field.\n\nResume text:\n{chunk[:2000]}"
                retry_response = llm.invoke([HumanMessage(content=retry_prompt)])
                retry_result = extract_json_from_llm(retry_response.content.strip())
                if retry_result:
                    retry_pi = retry_result.get("resume", retry_result).get("personal_info", {})
                    if retry_pi.get("full_name") or retry_pi.get("email"):
                        # Merge personal info back into original result
                        original_pi = result.get("resume", result).get("personal_info", {})
                        if not original_pi.get("full_name") and retry_pi.get("full_name"):
                            result["resume"]["personal_info"]["full_name"] = retry_pi["full_name"]
                        if not original_pi.get("email") and retry_pi.get("email"):
                            result["resume"]["personal_info"]["email"] = retry_pi["email"]
                        if not original_pi.get("phone") and retry_pi.get("phone"):
                            result["resume"]["personal_info"]["phone"] = retry_pi["phone"]
                        loc = retry_pi.get("location", {})
                        if isinstance(loc, dict):
                            orig_loc = result["resume"]["personal_info"].get("location", {})
                            if not orig_loc.get("city") and loc.get("city"):
                                result["resume"]["personal_info"]["location"]["city"] = loc["city"]
                            if not orig_loc.get("country") and loc.get("country"):
                                result["resume"]["personal_info"]["location"]["country"] = loc["country"]
                        logger.info(f"✓  Chunk {chunk_index + 1}: Retry enriched personal info")
                        return result

        logger.info(f"✓  Chunk {chunk_index + 1}/{total_chunks}: Parsed in {elapsed:.1f}s")
        return result

    except Exception as e:
        elapsed = time.time() - start
        logger.error(f"✗  Chunk {chunk_index + 1}/{total_chunks}: Failed in {elapsed:.1f}s — {e}")
        return {}


def merge_chunks(chunks: list[dict]) -> dict:
    """Merge chunk results into v1.0 schema with strict dedup."""
    merged = _empty_v1_schema()
    resume = merged["resume"]

    seen_exp = set()
    seen_skills = set()
    seen_certs = set()
    seen_edu = set()

    for chunk in chunks:
        if not chunk:
            continue

        r = chunk.get("resume", chunk)  # handle nested or flat

        # Personal info: first non-empty wins
        pi = r.get("personal_info", {})
        if isinstance(pi, dict):
            for f in ["full_name", "preferred_name", "headline", "email", "phone", "linkedin", "github", "portfolio"]:
                val = pi.get(f)
                if val and not resume["personal_info"].get(f):
                    resume["personal_info"][f] = str(val).strip()
            loc = pi.get("location", {})
            if isinstance(loc, dict):
                for lf in ["city", "state", "country"]:
                    if loc.get(lf) and not resume["personal_info"]["location"].get(lf):
                        resume["personal_info"]["location"][lf] = str(loc[lf]).strip()

        # Professional summary
        ps = r.get("professional_summary", {})
        if isinstance(ps, dict):
            if ps.get("summary_text") and not resume["professional_summary"]["summary_text"]:
                resume["professional_summary"]["summary_text"] = str(ps["summary_text"]).strip()
            if ps.get("years_experience"):
                try:
                    resume["professional_summary"]["years_experience"] = int(ps["years_experience"])
                except (ValueError, TypeError):
                    pass
            if ps.get("seniority_level") and not resume["professional_summary"]["seniority_level"]:
                resume["professional_summary"]["seniority_level"] = str(ps["seniority_level"]).strip()
            for item in ps.get("industries", []):
                s = str(item).strip()
                if s and s not in resume["professional_summary"]["industries"]:
                    resume["professional_summary"]["industries"].append(s)

        # Core skills: strict dedup
        cs = r.get("core_skills", {})
        if isinstance(cs, dict):
            for cat in ["technical_skills", "functional_skills", "tools_platforms", "methodologies", "domains"]:
                for skill in cs.get(cat, []):
                    s = str(skill).strip() if skill else ""
                    sl = s.lower()
                    if sl and sl not in seen_skills:
                        seen_skills.add(sl)
                        resume["core_skills"][cat].append(s)

        # Work experience: dedup by role+company
        for exp in r.get("work_experience", []):
            if not isinstance(exp, dict):
                continue
            role = str(exp.get("role_title", "")).strip()
            company = str(exp.get("company", "")).strip()
            key = (role.lower(), company.lower())
            if key in seen_exp or not (role or company):
                continue
            seen_exp.add(key)

            achievements = []
            for ach in exp.get("achievements", []):
                if isinstance(ach, dict) and ach.get("statement"):
                    achievements.append(ach)
                elif isinstance(ach, str) and ach.strip():
                    achievements.append({"statement": ach.strip(), "impact_metrics": {"type": "", "value": "", "unit": ""}})

            resume["work_experience"].append({
                "company": company,
                "company_industry": str(exp.get("company_industry", "")).strip(),
                "role_title": role,
                "employment_type": str(exp.get("employment_type", "full-time")).strip() or "full-time",
                "location": str(exp.get("location", "")).strip(),
                "start_date": str(exp.get("start_date", "")).strip(),
                "end_date": str(exp.get("end_date", "")).strip(),
                "duration_months": exp.get("duration_months"),
                "responsibilities": [str(r).strip() for r in exp.get("responsibilities", []) if r],
                "achievements": achievements,
                "tech_stack": [str(t).strip() for t in exp.get("tech_stack", []) if t],
                "project_tags": [str(t).strip() for t in exp.get("project_tags", []) if t],
                "stakeholders": [str(s).strip() for s in exp.get("stakeholders", []) if s],
            })

        # Projects
        for proj in r.get("projects", []):
            if not isinstance(proj, dict):
                continue
            name = str(proj.get("project_name", "")).strip()
            if name and name.lower() not in {p["project_name"].lower() for p in resume["projects"]}:
                resume["projects"].append({
                    "project_name": name,
                    "organization": str(proj.get("organization", "")).strip(),
                    "description": str(proj.get("description", "")).strip(),
                    "role": str(proj.get("role", "")).strip(),
                    "start_date": str(proj.get("start_date", "")).strip(),
                    "end_date": str(proj.get("end_date", "")).strip(),
                    "outcomes": [str(o).strip() for o in proj.get("outcomes", []) if o],
                    "technologies": [str(t).strip() for t in proj.get("technologies", []) if t],
                    "scale": proj.get("scale", {"users_affected": "", "budget": "", "regions": []}),
                })

        # Education
        for edu in r.get("education", []):
            if not isinstance(edu, dict):
                continue
            degree = str(edu.get("degree", "")).strip()
            inst = str(edu.get("institution", "")).strip()
            key = (degree.lower(), inst.lower())
            if key not in seen_edu and (degree or inst):
                seen_edu.add(key)
                resume["education"].append({
                    "institution": inst,
                    "degree": degree,
                    "field_of_study": str(edu.get("field_of_study", "")).strip(),
                    "start_year": str(edu.get("start_year", "")).strip(),
                    "end_year": str(edu.get("end_year", edu.get("year", ""))).strip(),
                    "achievements": [str(a).strip() for a in edu.get("achievements", []) if a],
                })

        # Certifications
        for cert in r.get("certifications", []):
            name = str(cert.get("name", "") if isinstance(cert, dict) else cert).strip()
            if name and name.lower() not in seen_certs:
                seen_certs.add(name.lower())
                resume["certifications"].append({
                    "name": name,
                    "issuing_body": str(cert.get("issuing_body", "")).strip() if isinstance(cert, dict) else "",
                    "issue_date": str(cert.get("issue_date", "")).strip() if isinstance(cert, dict) else "",
                    "expiry_date": str(cert.get("expiry_date", "")).strip() if isinstance(cert, dict) else "",
                    "credential_id": str(cert.get("credential_id", "")).strip() if isinstance(cert, dict) else "",
                })

        # Languages
        for lang in r.get("languages", []):
            if isinstance(lang, dict) and lang.get("language"):
                name = str(lang["language"]).strip()
                if name.lower() not in {l["language"].lower() for l in resume["languages"]}:
                    resume["languages"].append({"language": name, "proficiency": str(lang.get("proficiency", "")).strip()})

        # ATS keywords
        ats = r.get("ats_metadata", {})
        if isinstance(ats, dict):
            for kw in ats.get("keywords", []):
                s = str(kw).strip()
                if s and s not in resume["ats_metadata"]["keywords"]:
                    resume["ats_metadata"]["keywords"].append(s)

    # Sort experience: end_date DESC
    resume["work_experience"].sort(
        key=lambda x: "9999" if (x.get("end_date", "").lower() in ("present", "current", "now", "")) else (re.search(r'(\d{4})', x.get("end_date", "")) or type('', (), {'group': lambda s, n: "0000"})()).group(1),
        reverse=True
    )

    resume["ats_metadata"]["last_updated"] = datetime.utcnow().strftime("%Y-%m-%d")
    return merged


def _normalize_to_flat(v1_schema: dict) -> dict:
    """Convert v1.0 schema to flat dict for backward compat."""
    resume = v1_schema.get("resume", {})
    pi = resume.get("personal_info", {})
    ps = resume.get("professional_summary", {})
    cs = resume.get("core_skills", {})

    loc = pi.get("location", {})
    location_str = ", ".join(p for p in [loc.get("city", ""), loc.get("country", "")] if p) if isinstance(loc, dict) else ""

    experience = []
    for exp in resume.get("work_experience", []):
        achievements = [a.get("statement", "") for a in exp.get("achievements", []) if isinstance(a, dict)]
        achievements += exp.get("responsibilities", [])
        experience.append({
            "role": exp.get("role_title", ""),
            "company": exp.get("company", ""),
            "start_date": exp.get("start_date", ""),
            "end_date": exp.get("end_date", ""),
            "location": exp.get("location", ""),
            "achievements": [a for a in achievements if a],
        })

    skills = {}
    if cs.get("technical_skills"):
        skills["technical"] = cs["technical_skills"]
    if cs.get("tools_platforms"):
        skills["tools"] = cs["tools_platforms"]
    soft = (cs.get("functional_skills", []) or []) + (cs.get("methodologies", []) or [])
    if soft:
        skills["soft"] = soft
    if cs.get("domains"):
        skills["domains"] = cs["domains"]

    certifications = [c.get("name", "") for c in resume.get("certifications", []) if c.get("name")]

    return {
        "full_name": pi.get("full_name", ""),
        "email": pi.get("email", ""),
        "phone": pi.get("phone", ""),
        "location": location_str,
        "linkedin": pi.get("linkedin", ""),
        "github": pi.get("github", ""),
        "headline": pi.get("headline", ""),
        "summary": ps.get("summary_text", ""),
        "years_experience": ps.get("years_experience"),
        "seniority_level": ps.get("seniority_level", ""),
        "experience": experience,
        "skills": skills,
        "education": [{"degree": e.get("degree", ""), "institution": e.get("institution", ""), "year": e.get("end_year", "")} for e in resume.get("education", [])],
        "certifications": certifications,
        "languages": resume.get("languages", []),
        "preferences": resume.get("preferences", {}),
        "ats_metadata": resume.get("ats_metadata", {}),
        "interests": [],
    }


def parse_resume_with_ai(raw_text: str, model: str | None = None, api_key: str | None = None) -> dict:
    """
    Resume parser with progress logging.

    If model="deterministic", uses the Feature Scoring system (no LLM required).
    Otherwise, uses the specified LLM model for extraction.

    Returns flat dict with _full_schema key for v1.0 storage.
    """
    total_start = time.time()

    if not raw_text or not raw_text.strip():
        result = _empty_flat()
        result["_full_schema"] = _empty_v1_schema()
        return result

    # Use deterministic parser if requested
    if model and model.startswith("deterministic"):
        logger.info("━━━ DETERMINISTIC PARSE START ━━━")
        try:
            from app.ingestion.deterministic_parser import parse_resume_deterministic, parsed_resume_to_dict
            parsed = parse_resume_deterministic(raw_text)
            result = parsed_resume_to_dict(parsed)
            # Create v1 schema from deterministic parse
            v1_schema = _empty_v1_schema()
            v1_schema["resume"]["personal_info"]["full_name"] = parsed.name
            v1_schema["resume"]["personal_info"]["email"] = parsed.email
            v1_schema["resume"]["personal_info"]["phone"] = parsed.phone
            v1_schema["resume"]["personal_info"]["linkedin"] = parsed.linkedin
            if parsed.location:
                loc_parts = [p.strip() for p in parsed.location.split(",")]
                if len(loc_parts) >= 2:
                    v1_schema["resume"]["personal_info"]["location"]["city"] = loc_parts[0]
                    v1_schema["resume"]["personal_info"]["location"]["country"] = loc_parts[1]
                elif loc_parts:
                    v1_schema["resume"]["personal_info"]["location"]["city"] = loc_parts[0]
            # Populate core_skills from deterministic parser
            if parsed.skills:
                v1_schema["resume"]["core_skills"]["technical_skills"] = parsed.skills
            # Populate work_experience
            for exp in parsed.experience:
                # Parse dates properly - format is "Location • StartDate - EndDate"
                dates_raw = exp.dates
                start_date = ""
                end_date = ""
                location = exp.location
                if "•" in dates_raw:
                    # Split on bullet: "Location • StartDate - EndDate"
                    parts = dates_raw.split("•")
                    if len(parts) >= 2:
                        # First part is location
                        if not location:
                            location = parts[0].strip()
                        # Second part is dates
                        date_part = parts[1].strip()
                        if "-" in date_part:
                            date_parts = date_part.split("-", 1)
                            start_date = date_parts[0].strip()
                            end_date = date_parts[1].strip()
                        else:
                            start_date = date_part
                elif dates_raw:
                    start_date = dates_raw

                v1_schema["resume"]["work_experience"].append({
                    "company": exp.company,
                    "role_title": exp.title,
                    "start_date": start_date,
                    "end_date": end_date,
                    "location": location,
                    "achievements": [{"statement": b, "impact_metrics": {"type": "", "value": "", "unit": ""}} for b in exp.bullets],
                    "responsibilities": [],
                })
            # Populate education
            for edu in parsed.education:
                v1_schema["resume"]["education"].append({
                    "institution": edu.school,
                    "degree": edu.degree,
                    "field_of_study": "",
                    "end_year": edu.dates.split("•")[0].strip() if "•" in edu.dates else edu.dates,
                })
            # Populate certifications
            for cert in parsed.certifications:
                v1_schema["resume"]["certifications"].append({"name": cert, "issuing_body": ""})
            # Populate summary
            if parsed.summary:
                v1_schema["resume"]["professional_summary"]["summary_text"] = parsed.summary
            result["_full_schema"] = v1_schema
            elapsed = time.time() - total_start
            logger.info(f"━━━ DETERMINISTIC PARSE COMPLETE ━━━ {elapsed:.1f}s | "
                       f"{len(parsed.experience)} exp, {len(parsed.skills)} skills")
            return result
        except Exception as e:
            logger.error(f"Deterministic parser failed: {e}, falling back to LLM")
            # Fall through to LLM parsing

    try:
        chunks = chunk_resume(raw_text)
        if not chunks:
            result = _fallback_parse(raw_text)
            result["_full_schema"] = _empty_v1_schema()
            return result

        logger.info(f"━━━ RESUME PARSE START ━━━ {len(raw_text)} chars → {len(chunks)} chunks (model={model or 'default'})")

        # Pass 1: Fast extraction
        parsed_chunks = []
        for i, chunk in enumerate(chunks):
            result = parse_chunk_fast(chunk, i, len(chunks), model=model, api_key=api_key)
            parsed_chunks.append(result)

        # Merge
        merge_start = time.time()
        v1_schema = merge_chunks(parsed_chunks)
        logger.info(f"✓  Merge complete in {time.time() - merge_start:.1f}s")

        # Enrich missing personal info from raw text (regex fallback)
        resume_data = v1_schema.get("resume", {})
        pi = resume_data.get("personal_info", {})
        missing_fields = []
        if isinstance(pi, dict):
            if not pi.get("full_name"):
                missing_fields.append("name")
            if not pi.get("email"):
                missing_fields.append("email")
            if not pi.get("phone"):
                missing_fields.append("phone")
            loc = pi.get("location", {})
            if isinstance(loc, dict) and not loc.get("city") and not loc.get("country"):
                missing_fields.append("location")

        if missing_fields:
            logger.info(f"  Missing personal info after LLM: {missing_fields} — applying regex fallback")
            v1_schema = _enrich_missing_personal_info(raw_text, v1_schema)

        # Clean summary - remove header info that LLM may have included
        resume_data = v1_schema.get("resume", {})
        ps = resume_data.get("professional_summary", {})
        if isinstance(ps, dict) and ps.get("summary_text"):
            pi = resume_data.get("personal_info", {})
            ps["summary_text"] = _clean_summary(ps["summary_text"], pi)

        # Normalize
        flat = _normalize_to_flat(v1_schema)
        flat["_full_schema"] = v1_schema

        total_elapsed = time.time() - total_start
        resume = v1_schema.get("resume", {})
        logger.info(
            f"━━━ PARSE COMPLETE ━━━ {total_elapsed:.1f}s total | "
            f"{len(resume.get('work_experience', []))} exp, "
            f"{sum(len(resume.get('core_skills', {}).get(c, [])) for c in ['technical_skills', 'functional_skills', 'tools_platforms', 'methodologies', 'domains'])} skills, "
            f"{len(resume.get('certifications', []))} certs"
        )

        return flat

    except Exception as e:
        total_elapsed = time.time() - total_start
        logger.error(f"━━━ PARSE FAILED ━━━ {total_elapsed:.1f}s — {e}")
        result = _fallback_parse(raw_text)
        result["_full_schema"] = _empty_v1_schema()
        return result


def get_confidence_scores(raw_text: str) -> dict:
    return {}


def _enrich_missing_personal_info(raw_text: str, parsed: dict) -> dict:
    """
    Fill missing personal_info fields from raw text using regex heuristics.
    Called after LLM extraction to catch fields the model missed.
    """
    resume = parsed.get("resume", parsed)
    pi = resume.get("personal_info", {})
    if not isinstance(pi, dict):
        return parsed

    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]

    # --- Extract name if missing ---
    if not pi.get("full_name"):
        name_line = ""
        for line in lines[:8]:
            if not line:
                continue
            words = line.split()
            # Skip section headers (all caps, short)
            if len(words) <= 3 and line.isupper():
                common_headers = {"SUMMARY", "EXPERIENCE", "EDUCATION", "SKILLS", "CERTIFICATIONS", "PROJECTS", "CONTACT", "PROFILE"}
                if line in common_headers:
                    continue

            # Strategy 1: Standalone name line (no contact info)
            if not re.search(r'[@]', line) and not re.search(r'https?://|www\.', line, re.IGNORECASE):
                if not re.search(r'\d{3}[-.\s]?\d{3,4}[-.\s]?\d{3,4}', line):
                    if 1 <= len(words) <= 5 and any(c.isalpha() for c in line):
                        name_line = line
                        break

            # Strategy 2: Name at start of a header line with contact info
            # Pattern: "FIRSTNAME LASTNAME Title/Role ... | Phone | Email | LinkedIn"
            # The name is the first 2-4 words before any title/role keywords
            if '|' in line or '@' in line:
                words_in_line = line.split()
                title_keywords = {'Senior', 'Lead', 'Principal', 'Director', 'Manager', 'Engineer', 'Analyst', 'Specialist', 'Consultant', 'Architect', 'Officer', 'Executive', 'VP', 'CTO', 'CIO', 'CEO', 'Full-Time', 'Candidate'}
                # Find where the title starts (first title keyword or non-alpha word like /)
                name_words = []
                for w in words_in_line:
                    if w in title_keywords or not w.isalpha() or w.upper() == w and len(w) > 1 and w not in {'IT', 'UK', 'US', 'NZ', 'AI'}:
                        # Could be a title keyword, abbreviation, or all-caps word that's not a name
                        if w in title_keywords or not w.isalpha():
                            break
                        # All-caps word - could be part of name or abbreviation
                        name_words.append(w)
                    else:
                        break
                # If we didn't collect enough words, try a simpler approach
                if len(name_words) < 2:
                    name_words = []
                    for w in words_in_line:
                        if w.isalpha() and w[0].isupper():
                            name_words.append(w)
                            if len(name_words) >= 2:
                                break
                        else:
                            break
                if 2 <= len(name_words) <= 4:
                    name_line = ' '.join(name_words)
                    break

        if name_line:
            pi["full_name"] = name_line
            logger.info(f"  Regex fallback: extracted name '{name_line}'")

    # --- Extract email if missing ---
    if not pi.get("email"):
        email_match = re.search(r'[\w.-]+@[\w.-]+\.[\w]+', raw_text)
        if email_match:
            pi["email"] = email_match.group(0)
            logger.info(f"  Regex fallback: extracted email '{pi['email']}'")

    # --- Extract phone if missing ---
    if not pi.get("phone"):
        phone_match = re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,4}', raw_text)
        if phone_match:
            pi["phone"] = phone_match.group(0)
            logger.info(f"  Regex fallback: extracted phone '{pi['phone']}'")

    # --- Extract LinkedIn if missing ---
    if not pi.get("linkedin"):
        linkedin_match = re.search(r'linkedin\.com/in/[\w-]+', raw_text, re.IGNORECASE)
        if linkedin_match:
            pi["linkedin"] = f"https://{linkedin_match.group(0)}"
            logger.info(f"  Regex fallback: extracted LinkedIn '{pi['linkedin']}'")

    # --- Extract location if missing ---
    if not pi.get("location") or not (pi.get("location", {}).get("city") or pi["location"].get("country")):
        loc = pi.get("location", {"city": "", "state": "", "country": ""})
        if not loc.get("city") and not loc.get("country"):
            skip_location_words = {'Inc', 'Ltd', 'LLC', 'Corp', 'Company', 'Group', 'Team',
                                   'Manager', 'Director', 'VP', 'CEO', 'CTO', 'Specialist',
                                   'Engineer', 'Analyst', 'Consultant', 'Senior', 'Lead',
                                   'Principal', 'Officer', 'Executive', 'Project', 'IT', 'Infrastructure',
                                   'Limited', 'Healthcare', 'Pharmaceutical', 'Products'}

            # Find "City, Country/State" by locating commas and looking backward for city name
            search_text = raw_text[:2000]
            for comma_match in re.finditer(r',\s*([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,2})', search_text):
                rest = comma_match.group(1).strip()
                # Look backward from comma for city name (1-3 uppercase words not in skip list)
                before_comma = search_text[:comma_match.start()].rstrip()
                words_before = before_comma.split()
                city_words = []
                for w in reversed(words_before):
                    if w and w[0].isupper() and w.isalpha() and w not in skip_location_words:
                        city_words.insert(0, w)
                        if len(city_words) >= 3:
                            break
                    else:
                        break

                if city_words:
                    city = ' '.join(city_words)
                    if len(city_words) == 1 and len(city) <= 3:
                        continue
                    loc["city"] = city
                    rest_parts = [p.strip() for p in rest.split(",")]
                    if len(rest_parts) >= 2:
                        loc["state"] = rest_parts[0]
                        loc["country"] = rest_parts[1]
                    elif len(rest) <= 3:
                        loc["state"] = rest
                    else:
                        loc["country"] = rest
                    pi["location"] = loc
                    logger.info(f"  Regex fallback: extracted location '{city}, {rest}'")
                    break

    resume["personal_info"] = pi
    return parsed


def _clean_summary(summary: str, personal_info: dict) -> str:
    """
    Remove header info (name, title, location, contact) from summary text.
    The LLM sometimes includes the entire header line in the summary.
    Format: "NAME Title City, Country | Phone | Email | LinkedIn Summary text..."
    The actual summary comes AFTER the last pipe (or after contact info).
    """
    if not summary:
        return summary

    # First, try to extract content after the last pipe (most reliable)
    if '|' in summary:
        parts = summary.split('|')
        # Check if the last part looks like summary text (longer than contact info)
        last_part = parts[-1].strip()
        if len(last_part) > 30:
            # This is likely the actual summary
            cleaned = last_part
            # Still clean any remaining header fragments
        else:
            cleaned = summary
    else:
        cleaned = summary

    # Remove name if it appears at the start
    full_name = personal_info.get("full_name", "")
    if full_name and cleaned.upper().startswith(full_name.upper()):
        cleaned = cleaned[len(full_name):].strip()

    # Remove common title/headline patterns (order matters - longer patterns first)
    title_patterns = [
        r'Senior\s+Project\s+Manager\s*/\s*IT\s+Infrastructure\s+Specialist',
        r'Senior\s+Project\s+Manager',
        r'IT\s+Infrastructure\s+Specialist',
        r'/\s*IT\s+Infrastructure\s+Specialist',
        r'Project\s+Manager',
    ]
    for pattern in title_patterns:
        cleaned = re.sub(pattern, '', cleaned, count=1).strip()

    # Remove location patterns (City, Country) at the start
    cleaned = re.sub(r'^[A-Z][a-zA-Z\s]+,\s*[A-Z][a-zA-Z\s]+', '', cleaned).strip()

    # Remove phone numbers (require at least 7 digits to avoid matching year numbers like "24")
    cleaned = re.sub(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,4}', '', cleaned).strip()

    # Remove email addresses
    cleaned = re.sub(r'[\w.-]+@[\w.-]+\.[\w]+', '', cleaned).strip()

    # Remove LinkedIn URLs
    cleaned = re.sub(r'linkedin\.com/in/[\w-]+', '', cleaned).strip()

    # Remove pipe separators and clean up whitespace
    cleaned = re.sub(r'\s*\|\s*', ' ', cleaned).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()

    # Remove leading/trailing special characters and slashes
    cleaned = cleaned.strip('-.| /')

    # If the cleaned summary is too short or empty, return original
    if len(cleaned) < 20:
        return summary

    return cleaned


def _fallback_parse(raw_text: str) -> dict:
    result = _empty_flat()
    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
    for line in lines[:3]:
        if not re.search(r'[@\d]', line) and len(line.split()) <= 4 and len(line) > 2:
            result["full_name"] = line
            break
    email_match = re.search(r'[\w.-]+@[\w.-]+\.[\w]+', raw_text)
    if email_match:
        result["email"] = email_match.group(0)
    phone_match = re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,4}', raw_text)
    if phone_match:
        result["phone"] = phone_match.group(0)
    result["summary"] = raw_text[:500]
    return result


def _empty_flat() -> dict:
    return {"full_name": "", "email": "", "phone": "", "location": "", "linkedin": "", "github": "", "headline": "", "summary": "", "years_experience": None, "seniority_level": "", "experience": [], "skills": {"technical": [], "tools": [], "soft": []}, "education": [], "certifications": [], "languages": [], "preferences": {}, "ats_metadata": {}, "interests": []}


def _empty_v1_schema() -> dict:
    return {"schema_version": "1.0", "resume": {"personal_info": {"full_name": "", "preferred_name": None, "headline": "", "email": "", "phone": "", "location": {"city": "", "state": "", "country": ""}, "linkedin": "", "github": "", "portfolio": ""}, "professional_summary": {"summary_text": "", "years_experience": None, "seniority_level": "", "industries": []}, "core_skills": {"technical_skills": [], "functional_skills": [], "tools_platforms": [], "methodologies": [], "domains": []}, "work_experience": [], "projects": [], "education": [], "certifications": [], "achievements": [], "languages": [], "preferences": {"preferred_roles": [], "preferred_locations": [], "remote_preference": "", "salary_expectation": {"min": "", "max": "", "currency": ""}}, "ats_metadata": {"keywords": [], "completeness_score": 0, "last_updated": ""}}}
