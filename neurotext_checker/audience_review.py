"""Local candidate gaps for a viewer who does not know the narrative topic.

This is an editorial aid, not a simulated person or semantic comprehension test.
It deliberately has no dependency on the style-risk score.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re

WORD = re.compile(r"[А-Яа-яЁёA-Za-z0-9]+")
ROLE = r"(?:певиц\w*|певец|певца|музыкант\w*|гитарист\w*|исполнитель\w*|автор\w*|герой|героя|герое|парень|парня|девушк\w*|женщин\w*|мужчин\w*|персонаж\w*)"
ROLE_RE = re.compile(r"\b" + ROLE + r"\b", re.I)
NAME = r"[А-ЯЁ][а-яё]{2,}(?:\s+[А-ЯЁ][а-яё]{2,})?"
INTRO_RE = re.compile(r"\b(?i:" + ROLE + r")\s+(?:по имени\s+)?(" + NAME + r")|\b(" + NAME + r")\s*[,—–-]\s*(?:это\s+)?(?i:" + ROLE + r")")
QUESTIONS = (
    "Что зритель узнаёт в первых двух предложениях, не зная ни песни, ни её участников?",
    "Кто действует в каждом абзаце? Можно ли однозначно заменить каждое он/она/его/её именем или ролью?",
    "Все имена и специальные понятия объяснены до первого смыслового использования?",
    "Связаны ли короткие предложения причинно, или диктор перечисляет обрубленные мысли?",
    "Названы ли песня, название и цитата там, где на них ссылаются?",
    "Какой конкретный фрагмент звука или изображения подтверждает каждый вывод?",
)


@dataclasses.dataclass(frozen=True)
class AudienceGap:
    id: str
    start: int
    end: int
    fragment: str
    question: str
    explanation: str
    suggestion: str


@dataclasses.dataclass(frozen=True)
class AudienceReview:
    gaps: tuple[AudienceGap, ...]
    method: str = "deterministic-local-candidate-review"
    status: str = "manual-review-required"
    audience: str = "Зритель интернета, незнакомый с темой рассказа"
    limitations: str = "Эвристики ищут возможные разрывы контекста; отсутствие замечаний не доказывает понятность. Это не мнение реального зрителя и не проверка фактов."
    manual_questions: tuple[str, ...] = QUESTIONS
    reader_verdict: dict[str, object] | None = None

    def as_dict(self) -> dict[str, object]:
        return dataclasses.asdict(self)


def admit_reader_verdict(review: AudienceReview, payload: object, source_bytes: bytes) -> AudienceReview:
    """Admit an attributed external editorial opinion only for these exact bytes."""
    if not isinstance(payload, dict):
        raise ValueError("audience verdict must be a JSON object")
    if payload.get("source_sha256") != hashlib.sha256(source_bytes).hexdigest():
        raise ValueError("audience verdict source_sha256 mismatch: exact source bytes changed")
    for key in ("reviewer", "summary"):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise ValueError(f"audience verdict {key} must be a nonempty string")
    if payload.get("verdict") not in ("clear", "needs_revision"):
        raise ValueError("audience verdict must be clear or needs_revision")
    findings = payload.get("findings")
    if not isinstance(findings, list):
        raise ValueError("audience verdict findings must be a list")
    for finding in findings:
        if not isinstance(finding, dict) or any(not isinstance(finding.get(k), str) or not finding[k].strip()
                                               for k in ("fragment", "explanation", "suggestion")):
            raise ValueError("reader finding requires fragment, explanation, suggestion strings")
    if payload["verdict"] == "clear" and findings:
        raise ValueError("clear reader verdict cannot contain unresolved findings")
    if payload["verdict"] == "needs_revision" and not findings:
        raise ValueError("needs_revision reader verdict requires actionable findings")
    # Copy only validated contract fields. Arbitrary supplied markup/extra keys stay out.
    admitted = {key: payload[key] for key in ("source_sha256", "reviewer", "verdict", "summary", "findings")}
    admitted = json.loads(json.dumps(admitted, ensure_ascii=False))
    return dataclasses.replace(review, reader_verdict=admitted,
                               status="reader-reviewed-with-gaps" if review.gaps or findings else "reader-reviewed")


def review_narrative(text: str) -> AudienceReview:
    gaps: list[AudienceGap] = []

    def add(rule: str, start: int, end: int, question: str, explanation: str, suggestion: str) -> None:
        gaps.append(AudienceGap("audience." + rule, start, end, text[start:end], question, explanation, suggestion))

    # Keep offsets in the original source. Headings/list rows are not spoken prose.
    paragraphs = [m for m in re.finditer(r"[^\n]+(?:\n(?!\s*\n)[^\n]+)*", text)
                  if not re.match(r"\s*(?:#|\||[-*]\s|\d+[.)]\s)", m.group())]
    if not paragraphs:
        return AudienceReview(())
    first = paragraphs[0]
    # Capitalised names after a contextual dependency, rather than every title word.
    for m in re.finditer(r"\b(?:до|после|вслед за|вот зачем здесь)\s+(" + NAME + r")", text):
        prefix = "\n".join(p.group()[:max(0, m.end() - p.start())] for p in paragraphs if p.start() < m.end())
        def name_key(name: str) -> str:
            word = name.split()[0].lower()
            return word[:-1] if len(word) > 3 and word[-1] in "аыяуеои" else word
        name_stem = name_key(m.group(1))
        introduced = any(name_key(intro.group(1) or intro.group(2)) == name_stem for intro in INTRO_RE.finditer(prefix))
        explained_after = re.match(r"\s*[,—–-]\s*(?:это\s+)?" + ROLE, text[m.end():], re.I)
        if not introduced and not explained_after:
            add("unintroduced-name", m.start(), m.end(), "Кто это и почему мне нужно ждать этого человека?",
                "Имя используется как известный зрителю ориентир без представления роли.",
                "Сначала назовите роль человека; в крючке можно назвать часть песни или событие.")

    for p in paragraphs:
        body = p.group()
        # A paragraph with 'we hear one side' still has no antecedent for 'he'.
        pronoun = re.search(r"\b(?:Он|Она|Его|Её|ее|он|она|его|её)\b", body)
        if pronoun and not ROLE_RE.search(body[:pronoun.start()]):
            current_prefix = body[:pronoun.start()]
            named_subject = re.search(NAME + r"\s+(?:взял\w*|пел\w*|пиш\w*|поёт|поет|сказ\w*|рассказ\w*|застрял\w*)", current_prefix)
            # Only immediately established actors carry across paragraph boundaries.
            prev_p = next((q.group() for q in reversed(paragraphs) if q.end() <= p.start()), "")
            new_frame = re.search(r"\bмы\s+[^.!?]{0,45}(?:слышим|видим|узнаём|узнаем)\b", current_prefix, re.I)
            if not named_subject and (new_frame or (not ROLE_RE.search(prev_p) and not INTRO_RE.search(prev_p))):
                add("unanchored-pronoun", p.start() + pronoun.start(), p.start() + pronoun.end(),
                    "Кто именно здесь он или она: исполнитель, герой песни или другой человек?",
                    "До местоимения не найдена явная роль действующего лица в новом описании; перенос роли из предыдущего абзаца может быть неочевиден.",
                    "В начале абзаца назовите героя или исполнителя и отделите героя песни от автора.")
        for vague in re.finditer(r"\bназвани\w*\b", body, re.I):
            # A literal quotation or explicit English title in this paragraph provides evidence.
            if not re.search(r"[«\"][^»\"\n]{3,}[»\"]|[A-Z][a-z]+(?:\s+[A-ZIa-z][A-Za-z]*){2,}", body):
                add("vague-title", p.start() + vague.start(), p.start() + vague.end(),
                    "Какое название и что оно означает?",
                    "Есть ссылка на название, но в этом абзаце само название не приведено.",
                    "Назовите произведение и при необходимости переведите название в этой фразе.")
        sentences = list(re.finditer(r"[^.!?]+[.!?]+|[^.!?]+$", body))
        run: list[re.Match[str]] = []
        for s in sentences + [None]:
            short = s is not None and 2 <= len(WORD.findall(s.group())) <= 9
            if short:
                run.append(s)
                continue
            if len(run) >= 4 or (len(run) >= 3 and sum(len(WORD.findall(x.group())) for x in run) / len(run) <= 7):
                # A one- or two-sentence hook never triggers this structural candidate.
                add("fragmented-development", p.start() + run[0].start(), p.start() + run[-1].end(),
                    "Это законченная мысль с развитием или несколько обрубленных утверждений?",
                    "Подряд идут минимум три коротких предложения; проверьте связи и полноту объяснения.",
                    "Свяжите причины и последствия в естественную фразу; сохраните короткие реплики там, где они дают паузу.")
            run = []
    return AudienceReview(tuple(sorted(gaps, key=lambda g: (g.start, g.id))))
