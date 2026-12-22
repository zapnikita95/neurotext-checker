# Neurotext Checker

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Local first](https://img.shields.io/badge/Analysis-local%20first-00897B)](#quick-start)

**An explainable anti-neuroslop tool for Russian-language AI-assisted writing.**

I built Neurotext Checker after repeatedly encountering the same editorial mistakes across otherwise unrelated tasks. Whether I was writing a product page, a film article, a presentation, or instructions for an interface, language models kept falling back on a handful of familiar constructions. They would add an empty introductory phrase, repeat a statement in a heading and a paragraph, string together abrupt slogans, or manufacture a dramatic transition without explaining what had changed.

Each mistake was easy to correct in isolation. The frustrating part was seeing the same pattern return in the next generated text. I found myself explaining the same editorial preferences again and again, even after the surrounding content had changed. I wanted to turn those recurring corrections into a reusable, testable system that could inspect a draft at any point in the writing process.

The result is a deterministic editorial engine. It highlights the exact passages that need another look, explains the pattern it recognized, and offers a specific editing direction. The rules can be inspected and extended as new recurring problems emerge. That makes editorial quality a feedback loop: notice a mistake, describe the pattern, add a regression case, and check future drafts against it.

The goal is to spend less time repeating the same instructions and more time improving the substance of the writing. Human judgment remains the final editorial step; facts, sources, tone and the intended reader still require attention.

## What the tool catches

| Recurring pattern | Illustrative example | Editorial question |
| --- | --- | --- |
| Empty introductory phrases | `Стоит отметить, что…` | Is the opening adding any information? |
| Formulaic contrast | `Это не просто проверка, а настоящий прорыв.` | What concrete change makes the claim meaningful? |
| Fragmented rhythm | `Без установки. Без сложностей.` | Do the fragments communicate a complete, connected thought? |
| Explanatory filler in UI | `Чтобы загрузить файл, нажмите кнопку загрузки файла.` | Does the helper text add anything beyond the button label? |
| Weak narrative continuity | A new name or vague transition appears without context. | Can a reader follow the argument without knowing the author's background? |
| Unjustified repetition | The same benefit appears in the heading, subtitle and body. | Which occurrence carries the useful detail? |

These are editorial review prompts, with a precise location in the original document. A phrase may be appropriate in context. The tool cannot determine authorship.

## Product in practice

Neurotext Checker currently supports writing and editing through several interfaces:

- **Local browser UI and CLI** for inspecting individual drafts without an API key or network request.
- **Structured documents** with section, heading and UI-control roles so the engine can use context instead of treating the document as one flat string.
- **Publication, landing and presentation modes** with additional checks appropriate to different types of content.
- **Narrative audience review** for candidate context gaps, unclear references and abrupt changes of subject.
- **Batch editor** for CSV, XLSX, JSON and TXT, with protected phrases, job progress, previews and exports.
- **REST and MCP interfaces** so editors, applications and AI assistants can invoke the same reusable engine.
- **Optional model suggestions** using an explicitly supplied OpenRouter key, with per-request consent and spending limits.

### Engineering approach

```mermaid
flowchart LR
    A[Draft or structured document] --> B[Shared analysis engine]
    C[Editable rules] --> B
    B --> D[Exact findings and explanations]
    D --> E[Editor reviews and revises]
    E --> A
```

The system combines editable Russian-language rules, context-sensitive checks and regression tests. Reports include a risk index, coverage, finding identifiers, source offsets, explanations and suggested editorial actions. The risk index measures observed stylistic patterns. It is not a probability of AI authorship, a factuality score, or an approval to publish.

## Live verification

The hosted API and browser interface are deployed on an existing server. A public health endpoint is available at [Neurotext health](https://neurotext.193.124.35.77.sslip.io/health). The [hosted interface](https://neurotext.193.124.35.77.sslip.io/) requires its configured access token for analysis. You can run the local version freely using the instructions below.

During the 22 December 2026 verification, the authenticated MCP returned the following results for synthetic examples:

| Scenario | Observed result |
| --- | --- |
| Clear factual prose | Risk 0%, no findings |
| Introductory filler, formulaic contrast and fragmented slogans | Risk 44%, specific findings |
| A redundant helper sentence and its button label | Risk 38%, targeted `structure.ui-aisplaining` finding |

The hosted health, browser UI and batch UI returned HTTP 200; an analysis request without authorization returned HTTP 401. Rule-based analysis does not need an external language model. The public [editorial regression tests](tests/test_editorial_patterns.py) check these examples, exact source spans, and a useful UI instruction that should remain untouched.

<details>
<summary>История создания на русском</summary>

Я создал Neurotext Checker после того, как заметил, что в совершенно разных задачах нейросети допускают одни и те же редакторские ошибки. В статьях появлялись пустые вводные фразы, в презентациях одна мысль повторялась в заголовке и абзаце, а в интерфейсах модели объясняли действие, уже понятное из названия кнопки. Иногда текст менялся полностью, но привычные конструкции возвращались.

Исправить одну фразу несложно. Гораздо утомительнее снова объяснять ту же ошибку в следующем черновике. Мне хотелось собрать опыт такой редактуры в инструменте, который сохранял бы правила, замечал повторения и показывал конкретные места, требующие внимания. Так появилась система, в которой новую проблему можно описать правилом, добавить проверочный пример и убедиться, что следующий текст будет проверен по тому же критерию.

Чекер показывает найденный фрагмент, причину замечания и направление правки. Я могу использовать его прямо в процессе работы с текстом и затем решать, какая редактура улучшит материал. Сам процесс создания инструмента стал способом постепенно формализовать собственные редакторские требования и проверить их на разных типах документов.

</details>

## Quick start

Python 3.10+ is required for the local version. Install and launch in a virtual environment:

```bash
git clone https://github.com/zapnikita95/neurotext-checker.git
cd neurotext-checker
python -m venv .venv
# Activate the virtual environment before installing.
python -m pip install .
python -m neurotext_checker --serve
```

Open [http://127.0.0.1:8766](http://127.0.0.1:8766), paste a Russian-language draft, and inspect its findings. A quick terminal example is `python -m neurotext_checker tests/fixtures/slop.txt --format json`.

The local engine is offline and requires no API key. The following Russian-language documentation covers virtual-environment activation, the batch editor, authenticated REST/MCP, and optional external model suggestions.


## Подробная инструкция по запуску
Понадобится Python 3.10 или новее. Для REST API и MCP рекомендуется Python 3.12.

```bash
git clone https://github.com/zapnikita95/neurotext-checker.git
cd neurotext-checker
python -m venv .venv
```

Активируйте окружение:

- Windows PowerShell — `.\.venv\Scripts\Activate.ps1`
- Linux/macOS — `source .venv/bin/activate`

```bash
python -m pip install .
python -m neurotext_checker --serve
```

Откройте [http://127.0.0.1:8766](http://127.0.0.1:8766). Вставьте русский текст и запустите проверку.

### Командная строка

```bash
python -m neurotext_checker tests/fixtures/slop.txt
python -m neurotext_checker tests/fixtures/mixed.txt --format json
python -m neurotext_checker article.md --kind publication --format html --output report.html
python -m neurotext_checker --help
```

Параметр `--fail-above 35` позволяет завершить команду с ненулевым кодом при превышении порога риска.

### Пакетный редактор

```bash
python -m neurotext_checker.batch_app
```

Интерфейс доступен по адресу [http://127.0.0.1:8767](http://127.0.0.1:8767). Импортируйте файл, задайте защищённые фразы и после проверки скачайте результат. Редактор хранит очередь и результаты в локальной SQLite-базе, срок хранения — 24 часа.

## REST API и MCP со своим ключом

Установите зависимости сервера.

```bash
python -m pip install -r requirements-cloud.txt
```

Создайте уникальный токен доступа длиной не менее 24 символов. Скопируйте его из вывода команды в личное хранилище секретов.

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Установите переменную окружения и запустите сервер. Значение `YOUR_PRIVATE_TOKEN` замените на сгенерированный токен.

**Windows PowerShell**

```powershell
$env:NEUROTEXT_API_TOKEN = "YOUR_PRIVATE_TOKEN"
$env:PORT = "8767"
python -m neurotext_checker.cloud
```

**Linux и macOS**

```bash
export NEUROTEXT_API_TOKEN="YOUR_PRIVATE_TOKEN"
export PORT=8767
python -m neurotext_checker.cloud
```

Откройте [http://127.0.0.1:8767](http://127.0.0.1:8767) и введите токен. Проверка состояния доступна по `GET /health`.

В отдельном терминале установите тот же токен в `NEUROTEXT_API_TOKEN`. Пример REST-запроса на Python:

```python
import json
import os
from urllib.request import Request, urlopen

payload = {"text": "Стоит отметить, что это уникальное решение.", "kind": "article"}
request = Request(
    "http://127.0.0.1:8767/api/analyze",
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + os.environ["NEUROTEXT_API_TOKEN"],
    },
)
with urlopen(request) as response:
    report = json.load(response)
print(json.dumps(report, ensure_ascii=False, indent=2))
```

Ответ содержит `risk_percent`, `coverage_percent`, список `findings` и признак `review_required`. В режиме `presentation` включаются дополнительные проверки клиентских материалов.

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/health` | Состояние сервиса |
| POST | `/api/analyze` | Проверка текста или структурированного документа |
| GET | `/api/rules` | Доступные правила |
| POST | `/api/suggest` | Варианты правок через модель |
| GET | `/api/budget` | Состояние лимита модельных вызовов |

Для удалённого MCP используйте адрес `http://127.0.0.1:8767/mcp`, транспорт Streamable HTTP и заголовок `Authorization: Bearer YOUR_PRIVATE_TOKEN`. Доступен и локальный MCP через stdio:

```bash
python -m neurotext_checker.local_mcp
```

Пример настройки MCP-клиента для локального режима:

```json
{
  "mcpServers": {
    "neurotext": {
      "command": "python",
      "args": ["-m", "neurotext_checker.local_mcp"]
    }
  }
}
```

Если MCP-клиент запущен вне виртуального окружения, укажите абсолютный путь к Python этого окружения.

## Модельные правки с собственным ключом OpenRouter

Базовые правила продолжают работать без внешних запросов. Чтобы получить модельные варианты правок, создайте ключ в своём аккаунте OpenRouter и задайте `NEUROTEXT_OPENROUTER_API_KEY` перед запуском облачного сервера. По умолчанию используется `google/gemini-2.5-flash-lite`.

```powershell
$env:NEUROTEXT_OPENROUTER_API_KEY = "YOUR_OPENROUTER_KEY"
$env:NEUROTEXT_WEEKLY_BUDGET_USD = "1"
$env:NEUROTEXT_CALL_BUDGET_USD = "0.02"
```

Для Linux/macOS используйте `export` с теми же именами переменных. Перезапустите сервер. В браузерном интерфейсе запросите модельные правки либо отправьте JSON в `POST /api/suggest`:

```json
{"text": "Стоит отметить, что это уникальное решение.", "allow_external": true}
```

Текст отправляется провайдеру только при явном согласии на конкретный запрос (`allow_external: true`). Расчёт лимитов ведётся в локальной базе. Стоимость списывается с аккаунта владельца ключа у провайдера.

## Развёртывание

Для Docker:

```bash
docker build -t neurotext-checker .
docker run --rm -p 127.0.0.1:8767:8767 --env-file .env neurotext-checker
```

Скопируйте `.env.example` в `.env` и заполните собственные секреты перед запуском Docker. Для публикации сервера в интернете используйте HTTPS, настройте `NEUROTEXT_ALLOWED_HOSTS` и при необходимости `NEUROTEXT_ALLOWED_ORIGINS`. Токен доступа общий для одной установки, поэтому для отдельных пользователей удобно разворачивать независимые экземпляры.

## Проверка

```bash
python -m unittest discover -s tests
```

Тесты можно запустить без внешнего API-ключа. Для тестов REST и MCP установите `requirements-cloud.txt`.

## Лицензия

[MIT](LICENSE).
