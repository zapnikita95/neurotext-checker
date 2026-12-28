# Quality workflow

The Quality tab in the web interface has four checks for different stages of editing. They also work through the command line and authenticated HTTP/MCP. All four are deterministic operations using the existing editorial rules. They send no text to external model providers.

## Reader and audience

Choose `newcomer`, `customer`, `employer`, `specialist`, `reader`, or a custom audience; supply the aim of the text, the ideas the reader should take away, and optional term definitions. The report lists reader questions, text evidence, potential contradictions and unexplained terms. A custom audience uses the general question set. The `reader` profile also uses narrative checks for articles. Evidence may be exact, lexical, missing or potentially contradictory. A reader test still requires human judgment.

Example payload:

```json
{"text":"API доступен в кабинете. Клиент получает отчёт за 10 минут.","audience":"customer","goal":"Отправьте заявку","expected_takeaways":["отчёт за 10 минут","уведомление по почте"]}
```

The report locates the promised time, flags the unexplained abbreviation and asks for evidence of the submission step and email notification.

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
| Delivery | `/api/quality/delivery` | `check_delivery_quality` | `delivery` |
| Audience | `/api/quality/audience` | `check_audience_quality` | `audience` |
| Revision | `/api/quality/compare` | `compare_text_revisions` | `compare` |
| Corpus | `/api/quality/corpus` | `analyze_text_corpus` | `corpus` |

Save an example payload to `input.json` and run `python -m neurotext_checker --quality compare input.json` (replace the operation as needed). The same report can be downloaded from the UI as JSON. Cloud REST calls use the existing Bearer authorization. Local analysis needs no model API key.

Limits: audience text 100,000 characters, up to 20 expected takeaways and 30 glossary entries; each revision or corpus document up to 20,000 characters; a corpus of up to 100 documents and 300,000 characters total. Cloud request-size and rate limits also apply.

## Russian and English editorial rules

Choose `auto`, `ru` or `en` with `analyze_text`, `check_client_presentation`, the web language selector or CLI `--language`. Auto chooses one catalog per document. For mixed-language collections, specify the language per document when needed. English has its own regex catalog and conditional rules, including formulaic openings, inflated metaphors, generic claims, contrasts, three short promotional sentences in a row, repeated headings/UI instructions and irrelevant internal QA details in presentations. Language, exact spans and rule IDs are returned in the report. An English article can still use ordinary conjunctions, precise qualification, and factual contrasts. These are editorial signals, not evidence of AI authorship.

| Pattern | Candidate for revision | Factual alternative |
| --- | --- | --- |
| `en.empty-intro` | In today's fast-paced world, teams need tools. | The tool checks each draft before publication. |
| `en.stock-contrast` | It's not just a tool, but a transformative journey. | It flags phrases and explains each finding. |
| `en.structure.repetitive-cadence` | Faster. Smarter. Better. | The checker completes the local rule pass without a model call. |
| `en.presentation.internal-qa` | The audio hash matched the production manifest. | Listen to the generated announcement. |

## Publication review

`check_delivery_quality` and `/api/quality/delivery` run the style check and the target-audience check together. Supply `audience`, a non-empty `goal`, and at least one `expected_takeaways` item. Send `text` or a labelled `document` structure. `kind` can be `publication`, `presentation`, `landing` or `article`. English audience questions and explanations are native to the English mode. The report returns both inspections; `needs_review` indicates candidate issues. Even `ready_for_reader_review` requires a human reader. It is not a factual verification, publication approval or authorship detector.

```json
{"text":"I developed an MCP service. It processed 500 files.","language":"en","kind":"presentation","audience":"employer","goal":"Explain my role","expected_takeaways":["processed 500 files","saved 10 hours"],"glossary":{"MCP":"Model Context Protocol"}}
```

The checker locates the file count, asks for evidence of the time saved and flags the unexplained acronym. If the sentence says `did not save 10 hours`, the report marks a potential conflict rather than an exact positive finding.

## Manual rule improvement

When a recurring phrase escapes review, record a short anonymized example of the original, its revision, why it is misleading, the intended audience and language. Search existing rule IDs before adding a new one. Use the rule editor to add the language-specific custom rule, or propose a change to the corresponding builtin catalog. For a builtin rule, add an exact positive case and a legitimate counterexample to the language regression tests; run the complete test suite before release. Validate the actual report, not merely the regex. For portfolio or interface text, verify that the context-specific rule does not match an appropriate technical explanation, a quotation or a genuine instruction. For Russian rules, use the existing `tests/test_engine.py` and contextual regressions; for English, use `tests/test_english_editorial.py` and `tests/test_english_delivery.py`. Custom rules are edited explicitly and stored separately per language. A corpus report can supply examples, but never changes the catalog on its own.
