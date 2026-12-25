# Quality workflow

The Quality tab in the web interface has three checks for different stages of editing. They also work through the command line and authenticated HTTP/MCP. All three are local, deterministic operations using the existing editorial rules. They send no text to external model providers.

## Reader and audience

Choose `newcomer`, `customer`, `employer`, `specialist`, `reader`, or a custom audience; supply the aim of the text, the ideas the reader should take away, and optional term definitions. The report lists reader questions, text evidence, potential contradictions and unexplained terms. A custom audience uses the general question set. The `reader` profile also uses narrative checks for articles. Evidence may be exact, lexical, missing or potentially contradictory. A reader test still requires human judgment.

Example payload:

```json
{"text":"API доступен в кабинете. Клиент получает отчёт за 10 минут.","audience":"customer","goal":"Отправьте заявку","expected_takeaways":["отчёт за 10 минут","уведомление по почте"]}
```

The report locates the promised time, flags the unexplained abbreviation and asks for evidence of the submission step and email notification.

## Editorial meaning review and case studies

Every prose analysis returns a separate `editorial_review` object. It does not change `risk_percent`. The same review is included in the audience-quality operation, where the reader and goal are carried into the report and supplied glossary gaps are reused.

The ten checks are subject-independent: entity grounding, prerequisite order, significance, rationale, narrative continuity, agency, scope of claims, reference resolution, functional purpose and form. For example, the checker can point to an ambiguous first mention, a percentage change without a visible baseline, a reference pointing in the wrong direction, or a repeated paragraph. For each criterion it returns the question, editing guidance, status, candidate evidence, and exact source spans for specific review questions. It uses bounded English and Russian surface cues, not semantic certification; absent cues may be phrased differently. References are examined in the supplied text, not fetched, and visual layouts need a rendered-document review.

Choose `case_study` for a professional, scientific, technical, or other case: it inherits editorial-publication style rules and adds a case structure profile (situation, problem, action, evaluation, result). Missing signals are questions for the editor, not automatic failures or a fabricated measure of reader understanding. Examples:

```bash
python -m neurotext_checker case.md --kind case_study --format json
python -m neurotext_checker --quality audience case-review.json
```

```json
{"text":"We developed a prototype because the existing process had a bottleneck. The team reviewed the results.","kind":"case_study","audience":"employer","goal":"Explain the problem and how the team evaluated its solution"}
```

The semantic report uses `candidate_evidence`, `needs_review`, `manual_review` and `not_applicable`. None means an editor has approved the text. No external model is called, and no content is sent to a provider. The HTML/plain/JSON reports and the normal checker and Quality screens expose this review; REST and both MCP transports accept the same kind.

## Revision fidelity

Compare before/after versions. The checker reports added, removed and changed literals (numbers, units, links, quotations and identifiers), protected phrases, required claims, sentence pairing and polarity changes. Exact spans point to each revision. Lexical matching proposes evidence for review; a rewritten claim is not certified as semantically equivalent, and the original facts are not externally verified.

```json
{"original":"Цена 100 ₽. Сервис не отправляет данные вне системы.","revised":"Цена 200 ₽. Сервис отправляет данные вне системы.","protected_phrases":["100 ₽"],"required_claims":["не отправляет данные"]}
```

This produces both number-change and polarity-change findings. Protected phrases and required claims use exact supplied text.

## Repeated patterns across a collection

Upload a JSON array or enter texts separated by `---` in the UI. JSON allows document IDs and optional `kind`, `source` and `model` fields. Compare raw rule counts, affected-document counts and findings per 1,000 analyzed words. Repeated sentence/opening patterns retain sample evidence from the source documents. Grouping by model uses the label supplied by the editor; it does not identify a text's author or infer its model.

```json
{"documents":[{"id":"a","text":"Стоит отметить, что команда проверила качество текста.","source":"articles","model":"A"},{"id":"b","text":"Стоит отметить, что команда проверила качество отчёта.","source":"articles","model":"B"},{"id":"c","text":"В пятницу команда проверила отчёт.","source":"reports","model":"A"}]}
```

Two of the three documents contain the same editorial pattern. The report includes one repeated opening and a comparison of the two supplied model groups. Use stable rule IDs to investigate repeated findings and extend the existing custom rule catalog manually. This workflow does not modify the catalog automatically.

## Interfaces

| Operation | REST POST path | MCP tool | CLI operation |
| --- | --- | --- | --- |
| Audience | `/api/quality/audience` | `check_audience_quality` | `audience` |
| Revision | `/api/quality/compare` | `compare_text_revisions` | `compare` |
| Corpus | `/api/quality/corpus` | `analyze_text_corpus` | `corpus` |

Save an example payload to `input.json` and run `python -m neurotext_checker --quality compare input.json` (replace the operation as needed). The same report can be downloaded from the UI as JSON. Cloud REST calls use the existing Bearer authorization. Local analysis needs no model API key.

Limits: audience text 100,000 characters, up to 20 expected takeaways and 30 glossary entries; each revision or corpus document up to 20,000 characters; a corpus of up to 100 documents and 300,000 characters total. Cloud request-size and rate limits also apply.
