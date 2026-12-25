"""Language-aware editorial review, separate from the neuroslop risk score.

Deterministic cues locate passages and questions for a human/editor. A candidate
is not a finding of fact or a comprehension verdict. The case-study profile
inherits the general criteria and asks for evidence of the narrative stages.
"""
from __future__ import annotations

import re
from collections import Counter

MAX_EVIDENCE = 4
MAX_ISSUES = 6

# Questions apply across subject areas, not just companies or professional cases.
CRITERIA = (
    ("entity_context", "Определённость сущностей", "Понятно ли, что обозначает каждая новая сущность и какую роль она играет?", "Добавьте достаточный контекст при первом существенном упоминании, учитывая знания адресата."),
    ("knowledge_order", "Порядок введения знаний", "Введены ли необходимые понятия до того, как на них опирается изложение?", "Перенесите необходимое пояснение перед зависимым утверждением; не объясняйте очевидное для адресата."),
    ("significance", "Значимость информации", "Почему этот факт важен для цели текста и читателя?", "Поясните конкретное последствие, если оно не следует из уже изложенного."),
    ("rationale", "Достаточность обоснования", "Какие причины, условия или ограничения объясняют решение, изменение либо вывод?", "Назовите существенные основания выбора; не придумывайте альтернативы или причины."),
    ("continuity", "Непрерывность повествования", "Понятна ли связь предыдущего и следующего фрагментов?", "Укажите временную, причинную, логическую или тематическую связь, если она неочевидна."),
    ("agency", "Однозначность авторства и действий", "Кто совершил действие, сформулировал утверждение или получил результат?", "Уточните действующее лицо и отделите индивидуальное действие от коллективного результата."),
    ("scope", "Соразмерность утверждений доказательствам", "Сохраняются ли условия, область применимости, единицы измерения и степень уверенности?", "Уточните измеряемую величину, базу, период или группу, когда они необходимы; не добавляйте неподтверждённые данные."),
    ("references", "Разрешимость ссылок", "Можно ли однозначно определить объект ссылки и действительно ли он подтверждает утверждение?", "Укажите точный источник или фрагмент; проверьте доступность и соответствие фактическому положению."),
    ("purpose", "Функциональная целесообразность", "Какую функцию выполняет каждый фрагмент для предполагаемого читателя?", "Уберите повтор или лишний элемент только если значимый смысл и необходимый контекст сохраняются."),
    ("form", "Соответствие формы содержанию", "Помогают ли структура, заголовки и визуальная иерархия понять материал?", "Проверьте функцию элементов в конечном формате; текстовый анализ не видит фактическую вёрстку."),
)

def _rx(s: str) -> re.Pattern:
    return re.compile(s, re.I | re.UNICODE)

ROLE = _rx(r"\b(?:company|retailer|store|organization|project|product|platform|service|system|tool|team|author|artist|person|character|city|country|method|model|study|film|book|device|process|компани\w*|сет[ьи]\w*|магазин\w*|ритейлер\w*|организаци\w*|проект\w*|продукт\w*|платформ\w*|сервис\w*|систем\w*|инструмент\w*|команд\w*|автор\w*|геро[йяюе]\w*|город\w*|стран\w*|метод\w*|модел\w*|исследован\w*|фильм\w*|книг\w*|устройств\w*|процесс\w*)\b")
ENTITY = re.compile(r"(?<![\w/])(?:[A-ZА-ЯЁ][a-zа-яё]{2,}(?:[A-ZА-ЯЁ][\w-]+)?(?:\s+[A-ZА-ЯЁ][a-zа-яё]{2,})*)(?!\w)")
COMMON_INITIAL = set("The This That These Those It He She They We Our I My At In On When While After Before Later Next As For During Both Each One Some Because However But Therefore Context Results Introduction Case Application Solution Problem Conclusion Chapter Section Article Это Эта Эти Этот Он Она Они Мы Наш Наши Я В На После До Когда Затем Далее Однако Поэтому Но Для При Во Из И Как Каждый Оба Позже Сначала Затем Далее Контекст Результаты Задача Решение Вывод Глава Раздел".casefold().split())
DEPENDENT = _rx(r"^\s*(?:он|она|они|это|данный|указанн\w*|вышеуказанн\w*|таким образом|этот|эти|the former|the latter|he|she|they|it|this|these|that|such|the aforementioned)\b")
DEFINITION = _rx(r"\b(?:означа\w*|называ\w*|представля\w* собой|определя\w*|это|means|refers to|defined as|known as|is a|are a)\b")
CONSEQUENCE = _rx(r"\b(?:because(?: of)?|as a result|therefore|thus|consequently|so that|in order to|helps?\b|prevents?\b|leads? to|enables?\b|в результате|поэтому|таким образом|вследствие|из-за|чтобы|помога\w*|позволя\w*|меша\w*|привод\w* к|влия\w* на)\b")
REASON = _rx(r"\b(?:because|due to|since|therefore|so that|in order to|rather than|instead of|trade[- ]?off|constraint\w*|required|could only|потому что|так как|поскольку|поэтому|в силу|из-за|чтобы|вместо|ограничени\w*|компромисс\w*|требовал\w*|невозмож\w*)\b")
DECISION = _rx(r"\b(?:chose|selected|decided|adopted|adapted|reused|replaced|выбра\w*|реши\w*|предпоч\w*|замен\w*|адаптир\w*|переиспольз\w*)\b")
TRANSITION = _rx(r"\b(?:after|before|then|later|next|subsequently|for example|in turn|also|similarly|therefore|however|because|while|another|same|reused|затем|далее|после|до этого|позднее|например|в свою очередь|также|аналогичн\w*|однако|поэтому|поскольку|друг\w*|тот же|та же|переиспольз\w*)\b")
ACTOR = _rx(r"\b(?:I|we|my|our|the team|the author|the researcher|the company|the users?|the developers?|researchers?|engineers?|linguists?|я|мы|мной|нами|команд\w*|автор\w*|исследовател\w*|компани\w*|разработчик\w*|инженер\w*|лингвист\w*|пользовател\w*)\b")
ACTION = _rx(r"\b(?:built|designed|developed|implemented|created|reviewed|tested|identified|measured|introduced|discovered|adapted|processed|launched|разработ\w*|созда\w*|спроект\w*|внедр\w*|провери\w*|выяв\w*|измер\w*|обнаруж\w*|адаптир\w*|обработ\w*|запусти\w*)\b")
PASSIVE = _rx(r"\b(?:was|were|has been|have been)\s+(?:built|designed|developed|implemented|created|reviewed|tested|measured|decided|introduced|launched)\b|\b(?:был\w*|было|были)\s+(?:создан\w*|разработан\w*|внедр[её]н\w*|проверен\w*|решен\w*|запущен\w*)\b")
NUMBER = re.compile(r"(?<!\w)[+−-]?\d+(?:[.,]\d+)?\s*(?:%|п\.\s*п\.|pp\b|мс\b|ms\b|секунд\w*|seconds?\b|минут\w*|minutes?\b)", re.I)
CHANGE = _rx(r"\b(?:increas\w*|decreas\w*|reduc\w*|rose|fell|improv\w*|growth|uplift|рост\w*|вырос\w*|увелич\w*|сниз\w*|сократ\w*|улучш\w*)\b|[+−]\s*\d")
SCOPE = _rx(r"\b(?:from\b.{0,35}\bto|compared (?:to|with)|relative to|versus|vs\.?|baseline|among|within|per|previously|during|before|after|in the sample|с\s+\d[^.!?]{0,40}\bдо|по сравнению|относительно|от исходн\w*|в выборке|среди|на группу|прежн\w*|ранее|за период|до внедрен\w*|после внедрен\w*)\b")
SOURCE = _rx(r"https?://[^\s)>]+|\[[0-9]+\]|\b(?:according to|source:|published in|published on|study by|data from|по данным|источник:|опубликован\w*|исследовани\w* показал\w*)\b")
REF = _rx(r"\b(?:above|below|выше|ниже)\b")
REF_OBJECT = _rx(r"\b(?:links?|case stud(?:y|ies)|sources?|references?|figures?|tables?|charts?|diagrams?|appendix|ссылк\w*|источник\w*|таблиц\w*|рисун\w*|график\w*|диаграмм\w*|кейс\w*|приложени\w*)\b")
ANCHOR = _rx(r"https?://[^\s)>]+|\[[0-9]+\]|(?:^|\n)\s*(?:#{1,6}\s*)?(?:figure|table|chart|diagram|appendix|рисунок|таблица|график|диаграмма|приложение)\s+(?:\d+|[A-ZА-ЯЁ])\b")
PROBLEM = _rx(r"\b(?:problem|challenge|gap|missing|lack\w*|constraint\w*|unable|could not|couldn.t|difficult\w*|проблем\w*|задач\w*|пробел\w*|отсутств\w*|не хватал\w*|невозмож\w*|ограничен\w*|затрудн\w*)\b")
RESULT = _rx(r"\b(?:result\w*|measured|increas\w*|decreas\w*|reduc\w*|improv\w*|impact|outcome\w*|результат\w*|сниз\w*|вырос\w*|сократ\w*|улучш\w*|измер\w*|эффект\w*)\b")
HEAD = re.compile(r"(?m)^[ \t]*(#{1,6})[ \t]+([^\n]+)")
PARA = re.compile(r"\S[\s\S]*?(?=\n\s*\n|\Z)")


def _span(text: str, start: int, end: int) -> dict:
    return {"start": start, "end": end, "fragment": text[start:end]}


def _issue(text: str, start: int, end: int, message: str) -> dict:
    return {**_span(text, start, end), "question": message}


def _paragraphs(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in PARA.finditer(text)]


def _sentences(text: str, paragraphs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    from .engine import _sentences as engine_sentences
    return engine_sentences(text) or paragraphs


def _signals(text: str, spans: list[tuple[int, int]], pattern: re.Pattern) -> list[dict]:
    return [_span(text, a, b) for a, b in spans if pattern.search(text[a:b])][:MAX_EVIDENCE]


def _entities(text: str, sentences: list[tuple[int, int]]) -> tuple[list[dict], list[dict]]:
    evidence, issues, seen = [], [], set()
    for a, b in sentences:
        part = text[a:b]
        if part.startswith("#"): continue
        for match in ENTITY.finditer(part):
            name = match.group()
            if name.casefold() in COMMON_INITIAL or name.split()[0].casefold() in COMMON_INITIAL:
                continue
            # Sentence-initial single words are too ambiguous for a named-entity guess.
            if match.start() == 0 and " " not in name:
                continue
            key = name.casefold()
            if key in seen: continue
            seen.add(key)
            near = part[max(0, match.start()-85):min(len(part), match.end()+100)]
            if ROLE.search(near) or DEFINITION.search(near):
                if len(evidence)<MAX_EVIDENCE: evidence.append(_span(text, a, b))
            elif len(issues)<MAX_ISSUES:
                issues.append(_issue(text, a+match.start(), a+match.end(), "Что это за сущность, и достаточно ли читателю контекста при первом упоминании?"))
    return evidence, issues


def _paragraph_key(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.casefold()))


def review_editorial(text: str, *, kind: str = "article", audience: str = "", goal: str = "",
                     known_gaps: list[dict] | None = None) -> dict:
    """Return bounded evidence, questions and an optional case profile; no external calls."""
    paragraphs = _paragraphs(text)
    sentences = _sentences(text, paragraphs)
    case = kind == "case_study"
    findings = {}

    def add(key, evidence=(), issues=(), *, required=False, applicable=True):
        evidence, issues = list(evidence)[:MAX_EVIDENCE], list(issues)[:MAX_ISSUES]
        status = "needs_review" if issues or (required and not evidence) else "candidate_evidence" if evidence else "manual_review" if applicable else "not_applicable"
        if required and not evidence and not issues and paragraphs:
            a,b = paragraphs[0]
            issues = [_issue(text, a, min(b,a+300), "В тексте не найден явный сигнал по этому обязательному для кейса вопросу. Проверьте самостоятельно; сигнал мог быть сформулирован иначе.")]
        findings[key] = (status, evidence, issues)

    entities, entity_issues = _entities(text, sentences)
    for gap in known_gaps or ():
        if gap.get("id") in {"audience.unexplained_term", "audience.unintroduced-name", "audience.unintroduced-person"}:
            entity_issues.append(_issue(text, gap["start"], gap["end"], gap.get("suggestion","Проверьте контекст первого упоминания.")))
    add("entity_context", entities, entity_issues, required=False)

    first = paragraphs[0] if paragraphs else (0,0)
    dependency_issues = []
    if DEPENDENT.search(text[first[0]:first[1]]):
        dependency_issues.append(_issue(text, *first, "Достаточно ли введён предмет, на который опирается начальное утверждение?"))
    add("knowledge_order", _signals(text, sentences, DEFINITION), dependency_issues)
    add("significance", _signals(text, sentences, CONSEQUENCE), required=case)
    rationale = _signals(text, sentences, REASON)
    decisions = _signals(text, sentences, DECISION)
    decision_issues = []
    if decisions and not rationale:
        d=decisions[0]
        decision_issues.append(_issue(text,d["start"],d["end"],"Какие причины или ограничения объясняют выбор?"))
    add("rationale", rationale, decision_issues, required=case)

    transition_issues=[]
    for (a,b),(c,d) in zip(paragraphs,paragraphs[1:]):
        left,right=text[a:b],text[c:d]
        if left.startswith("#") or right.startswith("#"): continue
        lnames={m.group().casefold() for m in ENTITY.finditer(left) if m.group().casefold() not in COMMON_INITIAL and m.start()>0}
        rnames={m.group().casefold() for m in ENTITY.finditer(right) if m.group().casefold() not in COMMON_INITIAL and m.start()>0}
        # Only a tentative question on a changed named subject; don't flag mere absent connectives.
        if lnames and rnames and lnames.isdisjoint(rnames) and not TRANSITION.search(right[:200]):
            transition_issues.append(_issue(text,c,min(d,c+240),"Зачем здесь появилась новая сущность? Понятна ли её связь с предыдущей мыслью?"))
    add("continuity",_signals(text,sentences,TRANSITION),transition_issues)

    actor_evidence=[]; actor_issues=[]
    for a,b in sentences:
        part=text[a:b]
        if ACTOR.search(part) and ACTION.search(part): actor_evidence.append(_span(text,a,b))
        elif PASSIVE.search(part) and not ACTOR.search(part):
            actor_issues.append(_issue(text,a,b,"Кто выполнил это действие? Уточните только если это существенно для читателя."))
    add("agency",actor_evidence,actor_issues,required=case)

    scope_evidence=[]; scope_issues=[]
    for a,b in sentences:
        part=text[a:b]
        if NUMBER.search(part) and CHANGE.search(part):
            if SCOPE.search(part): scope_evidence.append(_span(text,a,b))
            else: scope_issues.append(_issue(text,a,b,"Что именно изменилось, относительно чего, для какой группы и периода? Проверьте границы числового утверждения."))
    add("scope",scope_evidence,scope_issues,applicable=bool(re.search(r"\d", text)))

    ref_evidence=_signals(text,sentences,SOURCE)
    ref_issues=[]
    anchors=list(ANCHOR.finditer(text))
    for a,b in sentences:
        part=text[a:b]
        if not REF_OBJECT.search(part): continue
        for match in REF.finditer(part):
            pos=a+match.start()
            upward=match.group().casefold() in {"above","выше"}
            candidates=[m for m in anchors if (m.end()<=a if upward else m.start()>=b)]
            if not candidates:
                ref_issues.append(_issue(text,a,b,"Не найден явный объект ссылки в указанном направлении. Проверьте её на исходном документе: при вставке текста ссылки и вёрстка могут пропасть."))
    if case and NUMBER.search(text) and not ref_evidence and not ref_issues and paragraphs:
        a,b=paragraphs[-1]
        ref_issues.append(_issue(text,a,b,"Где находится источник значимых результатов? Укажите проверяемый материал, если он доступен."))
    add("references",ref_evidence,ref_issues,applicable=bool(ref_evidence or ref_issues))

    keys=Counter(); duplicate_issues=[]
    for a,b in paragraphs:
        key=_paragraph_key(text[a:b])
        if len(key.split())>=6:
            keys[key]+=1
            if keys[key]>1:
                duplicate_issues.append(_issue(text,a,b,"Этот фрагмент повторяется. Нужен ли повтор для цели текста?"))
    add("purpose",[],duplicate_issues)
    headings=list(HEAD.finditer(text))
    form_evidence=[_span(text,m.start(),m.end()) for m in headings[:MAX_EVIDENCE]]
    form_issues=[]
    for prev,current in zip(headings,headings[1:]):
        if not text[prev.end():current.start()].strip():
            form_issues.append(_issue(text,prev.start(),prev.end(),"За заголовком сразу следует другой заголовок. Проверьте функцию раздела."))
        if len(current.group(1))-len(prev.group(1))>1:
            form_issues.append(_issue(text,current.start(),current.end(),"Пропущен уровень заголовка; проверьте структуру документа."))
    add("form",form_evidence,form_issues)

    criteria=[]
    for key,label,question,suggestion in CRITERIA:
        status,evidence,issues=findings[key]
        criteria.append({"id":"editorial."+key,"label":label,"question":question,"suggestion":suggestion,"status":status,"evidence":evidence,"issues":issues})
    stages=[]
    if case:
        for key,label,question,pattern in (
            ("context","Исходная ситуация","Что происходило до изменения, и на кого это влияло?",ROLE),
            ("problem","Задача","Какая исходная проблема или возможность обнаружена?",PROBLEM),
            ("action","Действия","Какое решение реализовано и кем?",ACTION),
            ("evaluation","Проверка","Как проверялись решение, ошибки или ограничения?",_rx(r"\b(?:test\w*|evaluat\w*|review\w*|validat\w*|check\w*|провер\w*|тест\w*|оцен\w*|валидир\w*|сравн\w*)\b")),
            ("result","Результат","Что изменилось и на чём основан вывод?",RESULT),
        ):
            ev=_signals(text,sentences,pattern)
            stages.append({"id":"case."+key,"label":label,"question":question,"status":"candidate_evidence" if ev else "needs_review","evidence":ev})
    return {"schema_version":1,"kind":kind,"audience":audience,"goal":goal,
            "criteria":criteria,"case_profile":stages if case else None,
            "summary":{"criteria_count":len(criteria),"criteria_needing_review":sum(x["status"]=="needs_review" for x in criteria),
                       "case_stages_needing_review":sum(x["status"]=="needs_review" for x in stages)},
            "review_required":True,"facts_verified":False,"human_comprehension_verified":False,"publication_assessed":False,
            "model_calls":0,"limitations":"Это кандидаты для редакторской проверки, а не автоматическое заключение о смысле, достоверности или визуальной вёрстке. Сигналы на русском и английском языках эвристические."}
