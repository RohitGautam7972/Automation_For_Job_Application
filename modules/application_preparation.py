from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class PreparationContext:
    candidate_name: str
    candidate_email: str
    headline: str
    summary: str
    skills: tuple[str, ...]
    education: tuple[str, ...]
    experience: tuple[str, ...]
    projects: tuple[str, ...]


def _words(value: str) -> set[str]:
    return {
        word.casefold()
        for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9+#._/-]*", value)
        if len(word) >= 2
    }


def build_preparation_context(
    profile: dict[str, object] | None,
    skills: Iterable[dict[str, object]],
    education: Iterable[dict[str, object]],
    experience: Iterable[dict[str, object]],
    projects: Iterable[dict[str, object]],
) -> PreparationContext:
    profile = profile or {}
    skills = [dict(item) if not isinstance(item, dict) else item for item in skills]
    education = [dict(item) if not isinstance(item, dict) else item for item in education]
    experience = [dict(item) if not isinstance(item, dict) else item for item in experience]
    projects = [dict(item) if not isinstance(item, dict) else item for item in projects]
    skill_names = tuple(
        str(item["skill_name"]).strip()
        for item in skills
        if str(item.get("skill_name", "")).strip()
    )
    education_names = tuple(
        " - ".join(
            str(item[key]).strip()
            for key in ("degree", "specialization", "institution_name")
            if str(item.get(key, "")).strip()
        )
        for item in education
    )
    experience_names = tuple(
        " - ".join(
            str(item[key]).strip()
            for key in ("designation", "company_name")
            if str(item.get(key, "")).strip()
        )
        for item in experience
    )
    project_names = tuple(
        str(item["project_name"]).strip()
        for item in projects
        if str(item.get("project_name", "")).strip()
    )
    return PreparationContext(
        candidate_name=str(profile.get("full_name", "")).strip(),
        candidate_email=str(profile.get("professional_email", "")).strip(),
        headline=str(profile.get("professional_headline", "")).strip(),
        summary=str(profile.get("professional_summary", "")).strip(),
        skills=skill_names,
        education=education_names,
        experience=experience_names,
        projects=project_names,
    )


def suggest_relevant_profile_items(
    context: PreparationContext,
    job_description: str,
) -> dict[str, tuple[str, ...]]:
    job_words = _words(job_description)
    skills = tuple(
        skill
        for skill in context.skills
        if _words(skill) & job_words
    )
    if not skills:
        skills = context.skills[:8]

    def relevance(items: tuple[str, ...]) -> tuple[str, ...]:
        ranked = sorted(
            ((len(_words(item) & job_words), item) for item in items),
            key=lambda value: (-value[0], value[1].casefold()),
        )
        return tuple(item for _, item in ranked[:5])

    return {
        "skills": skills,
        "education": relevance(context.education),
        "experience": relevance(context.experience),
        "projects": relevance(context.projects),
    }


def generate_application_drafts(
    context: PreparationContext,
    *,
    company_name: str,
    job_title: str,
    recruiter_name: str,
    job_description: str,
) -> dict[str, str]:
    name = context.candidate_name or "Candidate"
    recruiter = recruiter_name.strip() or "Hiring Team"
    company = company_name.strip() or "the company"
    position = job_title.strip() or "the open position"
    suggestions = suggest_relevant_profile_items(context, job_description)

    matched_skills = tuple(
        skill
        for skill in context.skills
        if skill.casefold() in job_description.casefold()
    )
    ordered_skills = tuple(dict.fromkeys((*suggestions["skills"], *matched_skills)))
    skills_text = ", ".join(ordered_skills)
    experience_text = "; ".join(suggestions["experience"])
    projects_text = "; ".join(suggestions["projects"])
    education_text = "; ".join(suggestions["education"])

    cover_paragraphs = [
        f"Dear {recruiter},",
        (
            f"I am writing to apply for the {position} position at {company}. "
            f"My professional profile highlights {context.headline or 'experience relevant to this role'}."
            if context.headline
            else f"I am writing to apply for the {position} position at {company}."
        ),
    ]
    evidence = []
    if experience_text:
        evidence.append(f"My relevant experience includes {experience_text}.")
    if projects_text:
        evidence.append(f"Relevant projects include {projects_text}.")
    if skills_text:
        evidence.append(f"My relevant skills include {skills_text}.")
    if education_text:
        evidence.append(f"My education includes {education_text}.")
    if evidence:
        cover_paragraphs.append(" ".join(evidence))
    if context.summary:
        cover_paragraphs.append(context.summary)
    cover_paragraphs.extend([
        f"I would welcome the opportunity to discuss how my background could contribute to {company}.",
        f"Thank you for your consideration.\n\nSincerely,\n{name}",
    ])

    subject = f"Application: {position}"
    if company:
        subject += f" — {company}"
    email_lines = [
        f"Dear {recruiter},",
        f"I would like to apply for the {position} position at {company}.",
    ]
    if skills_text:
        email_lines.append(f"My relevant skills include {skills_text}.")
    if experience_text:
        email_lines.append(f"Relevant experience: {experience_text}.")
    if projects_text:
        email_lines.append(f"Relevant projects: {projects_text}.")
    email_lines.extend([
        "I have attached my selected resume, if applicable.",
        f"Thank you for your consideration.\n\nBest regards,\n{name}",
    ])
    if context.candidate_email:
        email_lines[-1] += f"\n{context.candidate_email}"

    return {
        "subject": subject,
        "cover_letter": "\n\n".join(cover_paragraphs),
        "email_content": "\n".join(email_lines),
        "suggested_skills": ", ".join(ordered_skills),
        "suggested_experience": "; ".join(suggestions["experience"]),
        "suggested_projects": "; ".join(suggestions["projects"]),
        "suggested_education": "; ".join(suggestions["education"]),
    }
