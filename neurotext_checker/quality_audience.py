"""Audience-aware evidence review, built on the existing editorial engine."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from .audience_review import review_narrative
from .engine import STOPWORDS, WORD_RE, _sentences as _engine_sentences, analyze_text, resolve_language
from .landing_brief import parse_kind
from .fidelity import _POLARITY

PROFILE_QUESTIONS = {
    "newcomer": ("Незнакомый с темой читатель", (
        ("topic", "Что это за продукт или тема?", r"\b(?:это|сервис\w*|инструмент\w*|систем\w*|приложени\w*|игр\w*)\b"),
        ("actor", "Кто действует и что делает?", r"\b(?:пользовател\w*|клиент\w*|команд\w*|родител\w*|ребён\w*|ребен\w*|автор\w*)\b"),
        ("benefit", "Что получает человек в результате?", r"\b(?:получ\w*|помога\w*|эконом\w*|результат\w*|доступ\w*)\b"),
    )),
    "customer": ("Клиент", (
        ("need", "Какую проблему клиента решает предложение?", r"\b(?:проблем\w*|задач\w*|нужн\w*|помога\w*|сэконом\w*)\b"),
        ("benefit", "Какой конкретный результат получит клиент?", r"\b(?:получ\w*|результат\w*|эконом\w*|срок\w*|стоимост\w*|доступ\w*)\b"),
        ("action", "Какое действие клиент должен сделать дальше?", r"\b(?:остав\w*|отправ\w*|откро\w*|попроб\w*|выбер\w*|закаж\w*|свяж\w*|нажм\w*|подключ\w*)\b"),
    )),
    "employer": ("Работодатель", (
        ("role", "За что отвечал автор или кандидат?", r"\b(?:ответствен\w*|отвеча\w*|руковод\w*|роль\w*|разработ\w*|созда\w*)\b"),
        ("action", "Какие действия он выполнил?", r"\b(?:созда\w*|разработ\w*|внедр\w*|запуст\w*|исправ\w*|организ\w*)\b"),
        ("result", "Какой результат он получил и как его измерили?", r"\b(?:результат\w*|рост\w*|сократ\w*|увелич\w*|сниз\w*|провер\w*|\d+)\b"),
    )),
    "specialist": ("Специалист", (
        ("scope", "Какая задача, система или область рассматривается?", r"\b(?:задач\w*|систем\w*|метод\w*|сервис\w*|компонент\w*)\b"),
        ("evidence", "Какие данные и измерения поддерживают вывод?", r"\b(?:данн\w*|тест\w*|измер\w*|сравн\w*|эксперимент\w*|\d+)\b"),
        ("limits", "Каковы условия и границы применимости?", r"\b(?:услови\w*|огранич\w*|только|при|исключ\w*|допущ\w*)\b"),
    )),
    "reader": ("Читатель или зритель", (
        ("topic", "О чём текст и кто его главный участник?", r"\b(?:герой\w*|автор\w*|истори\w*|песня|фильм\w*|человек\w*|событи\w*)\b"),
        ("development", "Как связаны события и выводы?", r"\b(?:потому|поэтому|затем|после|причин\w*|результат\w*)\b"),
        ("context", "Кто и что упоминается впервые?", r"\b(?:певиц\w*|певец|герой\w*|называ\w*|автор\w*|персонаж\w*)\b"),
    )),
}
EN_PROFILES = {
    "newcomer": ("Reader unfamiliar with the subject", (
        ("topic", "What is the product or subject?", r"\b(?:is a|is an|tool|service|application|system|platform|project|app)\b"),
        ("actor", "Who does what?", r"\b(?:users?|customers?|writers?|editors?|teams?|developers?|I|you)\b"),
        ("benefit", "What can the reader or user achieve?", r"\b(?:find|send|save|reduce|receive|learn|check|result|access|helps?|allows?)\b"),
    )),
    "customer": ("Customer", (
        ("need", "Which customer problem does this solve?", r"\b(?:problem|need|struggle|delay|cost|manual|waste|avoid|reduce|help)\b"),
        ("benefit", "What concrete result will the customer get?", r"\b(?:receive|get|save|reduce|find|deliver|result|within|access)\b"),
        ("action", "What should the customer do next?", r"\b(?:try|install|download|submit|contact|choose|open|start|register|request)\b"),
    )),
    "employer": ("Employer", (
        ("role", "What did the candidate own or contribute?", r"\b(?:I|my|owned|responsible|led|designed|built|developed|implemented)\b"),
        ("action", "Which actions did the candidate take?", r"\b(?:designed|built|led|developed|implemented|launched|tested|fixed|shipped|integrated|wrote|created|migrated)\b"),
        ("result", "What result did the work produce, and how was it measured?", r"\b(?:results?|reduced|increased|saved|measured|tested|passed|delivered|\d+)\b"),
    )),
    "specialist": ("Specialist", (
        ("scope", "Which problem, system or method is covered?", r"\b(?:problem|system|method|component|service|pipeline|architecture|model)\b"),
        ("evidence", "What data or measurements support the claim?", r"\b(?:data|test|tests|measured|benchmark|sample|experiment|comparison|\d+)\b"),
        ("limits", "What are the conditions and limitations?", r"\b(?:only|when|limited|constraint|under|except|unless|requires|assumption)\b"),
    )),
    "reader": ("Reader or viewer", (
        ("topic", "Who or what is the story about?", r"\b(?:author|artist|person|story|song|film|character|event|band)\b"),
        ("development", "How are the events and conclusions connected?", r"\b(?:because|after|before|then|therefore|when|so|led|result)\b"),
        ("context", "How are new people or concepts introduced?", r"\b(?:called|named|author|artist|singer|writer|character|member|founded)\b"),
    )),
}
EN_STOPWORDS = frozenset("a an the this that these those of in on at to for from as by with and or but is are was were be been being it its they them their we our you your i my he she his her have has had do does did can could will would should may might must".split())
EN_COMMON_ACRONYMS = {"US", "UK", "EU", "AI", "PDF", "URL", "QR", "GB", "MB", "KB", "USD", "FAQ"}

ACRONYM = re.compile(r"(?<!\w)(?:[A-ZА-ЯЁ]{2,9})(?!\w)")
COMMON_ACRONYMS = {"РФ", "СССР", "США", "ИИ", "РАН", "ГОСТ", "МБ", "ГБ", "КБ", "PDF", "URL", "QR"}
MAX_EXPECTATIONS = 20
MAX_TEXT = 100_000


def _span(text: str, start: int, end: int) -> dict:
    return {"start": start, "end": end, "fragment": text[start:end]}


def _tokens(text: str) -> set[str]:
    return {word for word in WORD_RE.findall(text.casefold().replace("ё", "е")) if word not in STOPWORDS and word not in EN_STOPWORDS and len(word) > 1}


def _sentences(text: str) -> list[tuple[int, int, set[str]]]:
    return [(start, end, _tokens(text[start:end])) for start, end in _engine_sentences(text)]


def _polarity_conflict(expected: str, candidate: str) -> bool:
    return bool(_POLARITY.search(expected)) != bool(_POLARITY.search(candidate))


def _phrase_evidence(text: str, sentences: list[tuple[int, int, set[str]]], expected: str) -> tuple[str, dict | None]:
    parts = re.findall(r"\w+", expected, re.UNICODE)
    if parts:
        pattern = r"(?<!\w)" + r"[\s\W_]+".join(re.escape(part) for part in parts) + r"(?!\w)"
        exact = re.search(pattern, text, re.IGNORECASE)
        if exact:
            containing = next(((start, end) for start, end, _ in sentences
                               if start <= exact.start() < end), (exact.start(), exact.end()))
            nearby = text[containing[0]:containing[1]]
            if _polarity_conflict(expected, nearby):
                return "potential_conflict", _span(text, *containing)
            return "exact_evidence", _span(text, exact.start(), exact.end())
    wanted = _tokens(expected)
    if not wanted:
        return "not_located", None
    best = None
    best_overlap = 0.0
    for start, end, words in sentences:
        overlap = len(wanted & words) / len(wanted)
        if overlap > best_overlap and (len(wanted & words) >= 2 or len(wanted) == 1):
            best, best_overlap = (start, end), overlap
    if best and best_overlap >= 0.55:
        status = "potential_conflict" if _polarity_conflict(expected, text[best[0]:best[1]]) else "candidate_evidence"
        return status, _span(text, *best)
    return "not_located", None


def _has_definition(text: str, start: int, end: int) -> bool:
    prior = text[max(0, start - 120):start]
    following = text[end:min(len(text), end + 140)]
    # A local parenthesized expansion, acronym following an expansion, or explicit definition.
    if re.match(r"\s*\([^()\n]{4,100}\)", following):
        return True
    if prior.rstrip().endswith("(") and re.match(r"\s*\)", following):
        return len(WORD_RE.findall(prior.rstrip()[:-1].split("\n")[-1])) >= 2
    return bool(re.match(r"\s*(?:[—–:]\s*|это\s+|означа\w*\s+|stands for\s+|means\s+|is (?:a|an|the)\s+)[^.!?\n]{4,100}", following, re.I))


def _term_gaps(text: str, glossary: Mapping[str, str], profile: str, language: str) -> list[dict]:
    candidates = {}
    if profile != "specialist":
        for match in ACRONYM.finditer(text):
            term = match.group()
            if term not in (EN_COMMON_ACRONYMS if language == "en" else COMMON_ACRONYMS):
                candidates.setdefault(term.casefold(), (term, match.start(), match.end()))
    for term in glossary:
        match = re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.IGNORECASE)
        if match:
            candidates[term.casefold()] = (term, match.start(), match.end())
    gaps = []
    for term, start, end in list(candidates.values())[:50]:
        if _has_definition(text, start, end):
            continue
        definition = next((value for key, value in glossary.items() if key.casefold() == term.casefold()), "")
        gaps.append({"id": "audience.unexplained_term", **_span(text, start, end),
                     "explanation": "No local explanation was found at the first mention." if language == "en" else "При первом употреблении термина не найдено явного объяснения.",
                     "suggestion": (f"Explain the term at its first use: {definition}" if definition else "Expand or explain the term for this reader.") if language == "en" else f"Поясните термин при первом употреблении: {definition}" if definition else "Расшифруйте термин или поясните его значение для этого читателя."})
    return gaps


def check_audience(text: str, *, audience: str = "newcomer", kind: str = "article", goal: str = "",
                   expected_takeaways: Sequence[str] | None = None, glossary: Mapping[str, str] | None = None, language: str = "auto") -> dict:
    """Return grounded candidate reader questions and gaps; never infer human understanding."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must be a non-empty string")
    if len(text) > MAX_TEXT:
        raise OverflowError(f"text exceeds {MAX_TEXT} characters")
    if not isinstance(audience, str) or not audience.strip() or len(audience) > 120:
        raise ValueError("audience must be a non-empty string of at most 120 characters")
    if not isinstance(goal, str) or len(goal) > 300:
        raise ValueError("goal must be a string of at most 300 characters")
    if expected_takeaways is None:
        expected_takeaways = []
    if not isinstance(expected_takeaways, (list, tuple)) or len(expected_takeaways) > MAX_EXPECTATIONS or any(
        not isinstance(value, str) or not value.strip() or len(value) > 300 for value in expected_takeaways
    ):
        raise ValueError("expected_takeaways must contain at most 20 non-empty strings, each at most 300 characters")
    if glossary is None:
        glossary = {}
    if not isinstance(glossary, dict) or len(glossary) > 30 or any(
        not isinstance(term, str) or not term.strip() or len(term) > 80 or not isinstance(definition, str)
        or not definition.strip() or len(definition) > 300 for term, definition in glossary.items()
    ):
        raise ValueError("glossary must contain at most 30 non-empty term/definition pairs")
    kind = parse_kind(kind)
    profile = audience.strip().casefold()
    language = resolve_language(text, language)
    profiles = EN_PROFILES if language == "en" else PROFILE_QUESTIONS
    fallback = profiles["newcomer"]
    title, questions = profiles.get(profile, (audience.strip(), fallback[1]))
    if profile not in profiles:
        profile = "custom"
    report = analyze_text(text, kind=kind, language=language).as_dict()
    sentences = _sentences(text)
    checks = []
    for identifier, question, cue in questions:
        candidates = [(_span(text, start, end)) for start, end, _ in sentences if re.search(cue, text[start:end], re.I)]
        checks.append({"id": f"audience.question.{identifier}", "question": question,
                       "status": "candidate_evidence" if candidates else "not_located", "evidence": candidates[:2]})
    expectations = []
    for identifier, expected in [("goal", goal)] + [(f"takeaway-{i+1}", value) for i, value in enumerate(expected_takeaways)]:
        if not expected.strip():
            continue
        status, evidence = _phrase_evidence(text, sentences, expected.strip())
        expectations.append({"id": identifier, "expected": expected.strip(), "status": status,
                             "evidence": evidence})
    gaps = _term_gaps(text, glossary, profile, language)
    briefing = report.get("stranger_briefing")
    if briefing:
        for gap in briefing.get("gaps", []):
            start, end = gap["start"], gap["end"]
            gaps.append({"id": gap["id"], **_span(text, start, end), "explanation": gap["explanation"], "suggestion": gap["suggestion"]})
    narrative = review_narrative(text).as_dict() if language == "ru" and profile == "reader" and kind in ("article", "publication") else None
    if narrative:
        gaps.extend(narrative["gaps"])
    unresolved = [check for check in expectations if check["status"] != "exact_evidence"]
    missing_questions = [check for check in checks if check["status"] == "not_located"]
    return {
        "schema_version": 1, "kind": "audience_quality", "document_kind": kind, "language": language,
        "audience": {"profile": profile, "label": title}, "goal": goal,
        "style_risk_percent": report["risk_percent"], "checks": checks,
        "expectations": expectations, "gaps": sorted(gaps, key=lambda gap: (gap["start"], gap["id"])),
        "stranger_briefing": briefing, "narrative_review": narrative,
        "summary": {"gap_count": len(gaps), "expectation_count": len(expectations),
                    "unresolved_expectations": len(unresolved), "questions_without_evidence": len(missing_questions)},
        "status": "needs_review" if gaps or unresolved or missing_questions else "ready_for_reader_review",
        "review_required": True, "human_comprehension_verified": False, "facts_verified": False,
        "publication_assessed": False, "model_calls": 0,
        "method": "deterministic evidence and reader-question candidates; human review required",
    }
