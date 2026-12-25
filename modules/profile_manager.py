from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path


SKILL_CATEGORIES = (
    "Programming languages",
    "Frontend development",
    "Backend development",
    "Artificial intelligence",
    "Machine learning",
    "Generative AI",
    "Agentic AI",
    "Databases",
    "Cloud platforms",
    "Developer tools",
    "Other skills",
)


def extract_resume_text(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".txt":
        return content.decode("utf-8-sig", errors="replace")
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as error:
            raise ValueError("PDF resume parsing support is not installed.") from error
        reader = PdfReader(BytesIO(content))
        return "\n".join(str(page.extract_text() or "") for page in reader.pages)
    if suffix == ".docx":
        try:
            from docx import Document
        except ImportError as error:
            raise ValueError("DOCX resume parsing support is not installed.") from error
        document = Document(BytesIO(content))
        lines = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                lines.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(lines)
    raise ValueError("Unsupported resume format.")


def parse_resume_text(text: str) -> dict[str, object]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    email_match = re.search(r"\b[A-Z0-Z._%+-]+@[A-Z0-Z.-]+\.[A-Z]{2,}\b", normalized, re.IGNORECASE)
    # Correct the deliberately broad character class by using the standard email expression.
    if email_match is None:
        email_match = re.search(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", normalized)
    phone_match = re.search(r"(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{2,4}", normalized)
    url_matches = re.findall(r"https?://[^\s]+", normalized, re.IGNORECASE)
    linkedin = next((url.rstrip(".,)") for url in url_matches if "linkedin.com" in url.lower()), "")
    github = next((url.rstrip(".,)") for url in url_matches if "github.com" in url.lower()), "")
    portfolio = next(
        (
            url.rstrip(".,)")
            for url in url_matches
            if "linkedin.com" not in url.lower() and "github.com" not in url.lower()
        ),
        "",
    )

    full_name = ""
    for line in lines[:8]:
        candidate = re.sub(r"\b(resume|curriculum vitae|cv)\b", "", line, flags=re.IGNORECASE).strip(" |,-")
        if candidate and "@" not in candidate and not re.search(r"https?://", candidate, re.I):
            words = candidate.split()
            if 1 < len(words) <= 5 and all(re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", word) for word in words):
                full_name = candidate
                break

    headline = ""
    if full_name:
        full_name_index = next((i for i, line in enumerate(lines) if full_name.lower() in line.lower()), -1)
        for line in lines[full_name_index + 1:full_name_index + 4]:
            if "@" not in line and not re.search(r"https?://|phone|tel:", line, re.I):
                headline = line.strip(" |,-")
                break

    skills = parse_skills(normalized)
    return {
        "full_name": full_name,
        "professional_email": email_match.group(0).rstrip(".,") if email_match else "",
        "phone_number": phone_match.group(0).strip() if phone_match else "",
        "linkedin_url": linkedin,
        "github_url": github,
        "portfolio_url": portfolio,
        "professional_headline": headline,
        "professional_summary": "",
        "skills": skills,
    }


def parse_skills(text: str) -> list[dict[str, str]]:
    vocabulary = {
        "Programming languages": ("python", "java", "javascript", "typescript", "c#", "c++", "go", "rust", "ruby", "php", "swift", "kotlin"),
        "Frontend development": ("react", "angular", "vue", "html", "css", "streamlit", "next.js"),
        "Backend development": ("flask", "django", "fastapi", "node.js", "express", ".net", "spring"),
        "Artificial intelligence": ("artificial intelligence", "computer vision", "nlp", "natural language processing"),
        "Machine learning": ("machine learning", "scikit-learn", "tensorflow", "pytorch", "keras", "xgboost"),
        "Generative AI": ("generative ai", "large language models", "llm", "rag", "prompt engineering"),
        "Agentic AI": ("agentic ai", "agents", "langchain", "mcp"),
        "Databases": ("sql", "postgresql", "mysql", "sqlite", "mongodb", "redis"),
        "Cloud platforms": ("aws", "azure", "google cloud", "gcp", "docker", "kubernetes"),
        "Developer tools": ("git", "github", "jira", "ci/cd", "linux", "vs code"),
    }
    lowered = " " + text.lower() + " "
    results: list[dict[str, str]] = []
    for category, terms in vocabulary.items():
        for term in terms:
            pattern = r"(?<![A-Za-z0-9])" + re.escape(term.lower()) + r"(?![A-Za-z0-9])"
            if re.search(pattern, lowered):
                results.append({"category": category, "skill_name": term.upper() if len(term) <= 3 else term})
    return results
