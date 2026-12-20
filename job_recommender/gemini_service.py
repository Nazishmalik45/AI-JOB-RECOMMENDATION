"""Gemini (Google AI) integration.

Used for plain-language help on top of JobNexa's own matching engine:
  * seekers:    "AI career coach" advice for a job, and a personalised learning plan for missing skills
  * recruiters: a short, neutral candidate summary (decision support only)
  * admins:     a written summary of the aggregated Reports & Analytics figures

Privacy: prompts never contain names, e-mail addresses, phone numbers or other contact details, only
skills, levels, years and job requirements (or aggregated counts for reports).
Performance: answers are cached in ``ai_insights`` (7 days), every call has a timeout, and every call or
failure is recorded in ``ai_logs`` for the AI Recommendation Management page. If Gemini is not configured
or fails, callers fall back to JobNexa's built-in rule-based text, so the app always keeps working.

The API key is read from the GEMINI_API_KEY environment variable (put it in the .env file).
"""
import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from flask import current_app

import config
import settings_service as ss

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
SYSTEM = ("You are JobNexa AI's career assistant for students and early-career job seekers in Pakistan. "
          "Be practical, encouraging and specific. Use short paragraphs or bullet points, plain English, "
          "no markdown headings, at most 180 words. Never invent facts about the person.")


class GeminiError(Exception):
    pass


def api_key():
    try:
        return current_app.config.get("GEMINI_API_KEY", config.GEMINI_API_KEY) or ""
    except RuntimeError:
        return config.GEMINI_API_KEY


def status(db):
    """(available, message) for the admin page and the UI."""
    if not api_key():
        return False, "Not configured: add GEMINI_API_KEY to the .env file and restart the app."
    if not ss.get(db, "gemini_enabled"):
        return False, "Turned off in Admin settings."
    return True, f"Ready ({ss.get(db, 'gemini_model')})."


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _log(db, purpose, model, ok, cached, ms, error=""):
    db.execute("INSERT INTO ai_logs (purpose, model, ok, cached, duration_ms, error, created_at) VALUES (?,?,?,?,?,?,?)",
               (purpose, model, 1 if ok else 0, 1 if cached else 0, ms, error[:300], _now()))


def _post(model, prompt, max_tokens):
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_tokens},
    }).encode()
    req = urllib.request.Request(API.format(model=model), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key()})
    try:
        with urllib.request.urlopen(req, timeout=config.GEMINI_TIMEOUT) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("error", {}).get("message", "")
        except Exception:
            pass
        raise GeminiError(f"HTTP {e.code}: {detail or e.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GeminiError(f"Could not reach Gemini ({getattr(e, 'reason', e)}). Check the internet connection.") from None
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError):
        reason = (data.get("promptFeedback") or {}).get("blockReason") or "empty answer"
        raise GeminiError(f"Gemini returned no text ({reason}).") from None
    if not text:
        raise GeminiError("Gemini returned an empty answer.")
    return text


def generate(db, purpose, prompt, cache_parts, max_tokens=600, refresh=False):
    """Returns (text, error). text is None when Gemini is unavailable or failed."""
    ok, msg = status(db)
    if not ok:
        return None, msg
    model = ss.get(db, "gemini_model") or config.GEMINI_MODEL
    key = hashlib.sha256(json.dumps([purpose, model, cache_parts], sort_keys=True, default=str).encode()).hexdigest()
    if not refresh:
        row = db.execute("SELECT text, created_at FROM ai_insights WHERE cache_key = ?", (key,)).fetchone()
        if row and row["created_at"] >= (datetime.now() - timedelta(days=config.GEMINI_CACHE_DAYS)).strftime("%Y-%m-%d %H:%M:%S"):
            _log(db, purpose, model, True, True, 0)
            db.commit()
            return row["text"], None
    start = time.perf_counter()
    try:
        try:
            text = _post(model, prompt, max_tokens)
        except GeminiError as e:
            if "HTTP 404" in str(e) and model != config.GEMINI_FALLBACK_MODEL:     # model renamed or retired
                model = config.GEMINI_FALLBACK_MODEL
                text = _post(model, prompt, max_tokens)
            else:
                raise
    except GeminiError as e:
        _log(db, purpose, model, False, False, int((time.perf_counter() - start) * 1000), str(e))
        db.commit()
        msg = str(e)
        if "HTTP 400" in msg or "HTTP 401" in msg or "HTTP 403" in msg:
            msg += " Check that GEMINI_API_KEY in .env is a valid Gemini API key."
        return None, msg
    db.execute("INSERT INTO ai_insights (cache_key, purpose, text, model, created_at) VALUES (?,?,?,?,?) "
               "ON CONFLICT(cache_key) DO UPDATE SET text=excluded.text, model=excluded.model, created_at=excluded.created_at",
               (key, purpose, text, model, _now()))
    _log(db, purpose, model, True, False, int((time.perf_counter() - start) * 1000))
    db.commit()
    return text, None


def test_connection(db):
    text, err = generate(db, "admin_test", "Reply with exactly: JobNexa AI connection OK", ["test", _now()], 20, refresh=True)
    return (True, text) if text else (False, err)


# ---------------------------------------------------------------- prompt builders (no personal identifiers)
def _profile_lines(user):
    skills = ", ".join(f"{s} ({lvl})" for s, lvl in sorted(user["skills"].items())) or "none listed"
    return (f"Education level: {config.EDUCATION_LEVELS.get(user.get('education_level'), 'not given')}. "
            f"Work experience: {user.get('experience') or 0} years. Skills: {skills}. "
            f"Career interests: {', '.join(sorted(user.get('interests') or [])) or 'not given'}.")


def job_advice_prompt(user, job, match):
    return (f"A job seeker wants advice about this job.\n"
            f"JOB: {job['title']} ({job['category']}), {job['work_mode']}, {job['job_type']}, "
            f"needs {config.EDUCATION_LEVELS.get(job['min_education'])} and {job['min_experience']}+ years. "
            f"Required skills: {', '.join(match['matched'] + match['missing'])}.\n"
            f"PROFILE: {_profile_lines(user)}\n"
            f"JobNexa's match score: {match['score']}%. Matching skills: {', '.join(match['matched']) or 'none'}. "
            f"Missing: {', '.join(match['missing']) or 'none'}.\n"
            "Explain in 2-3 sentences why the score is what it is, then give 3 concrete next steps to become a "
            "stronger applicant, and one tip for the application or interview.")


def learning_plan_prompt(user, job_title, missing, weak):
    return (f"Make a 4-week learning plan for a job seeker targeting '{job_title}'.\n"
            f"PROFILE: {_profile_lines(user)}\n"
            f"Missing skills: {', '.join(missing) or 'none'}. Skills to strengthen: {', '.join(weak) or 'none'}.\n"
            "Give one line per week (Week 1 ... Week 4) with what to learn and a small project to prove it. "
            "Prefer free resources. End with one sentence on how to show these skills on a CV.")


def candidate_summary_prompt(profile, job_title, match, job_skills):
    skills = ", ".join(f"{s['name']} ({s['proficiency']})" for s in profile["skills"]) or "none listed"
    exp = "; ".join(f"{x['title']} ({x['employment_type']})" for x in profile["experiences"]) or "not shared or none"
    proj = "; ".join(f"{p['title']} [{p['technologies']}]" for p in profile["projects"]) or "not shared or none"
    req = ", ".join(f"{s['name']} ({s['importance']}, {s['proficiency']})" for s in job_skills) or "not structured"
    return ("You support a recruiter's review. You never decide whether to hire or reject; you summarise evidence.\n"
            f"JOB: {job_title}. Requirements: {req}.\n"
            f"CANDIDATE (anonymised): education level {config.EDUCATION_LEVELS.get(profile['education_level'], 'not given')}, "
            f"{profile['experience_years']} years experience. Skills: {skills}. Experience: {exp}. Projects: {proj}.\n"
            f"JobNexa match score: {match['score']}%. Missing required skills: {', '.join(match['missing']) or 'none'}.\n"
            "Write: Strengths (2-3 bullets), Gaps to verify (2-3 bullets), and 3 interview questions that test the gaps. "
            "Be neutral and do not mention age, gender, religion or other personal characteristics.")


def report_summary_prompt(figures):
    return ("Summarise these aggregated platform statistics for the JobNexa AI admin in 5 bullet points: trends, "
            "what is going well, what needs attention, and one recommended action. Only use these numbers.\n"
            + json.dumps(figures, default=str))
