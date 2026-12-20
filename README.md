# Neurotext Checker

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

Редакторский инструмент для проверки русского текста. Подсвечивает нейроклише, рекламную воду, машинный ритм, повторения и неясные формулировки. Для каждого замечания показывает фрагмент, причину и возможную правку.

Обычная проверка выполняется локально, бесплатно и без API-ключа. Индекс риска оценивает шаблонность стиля. Определять авторство ИИ и проверять достоверность фактов с его помощью нельзя.

## Возможности

- Проверка текста, Markdown, HTML и структурированных документов с заголовками, абзацами и элементами интерфейса.
- Режимы для статей, публикаций, лендингов и презентаций.
- Отчёты в текстовом, JSON- и HTML-формате с точными координатами замечаний.
- Дополнительная проверка рассказа на разрывы контекста для незнакомого читателя.
- Редактируемые правила, браузерный интерфейс, CLI, REST API и MCP.
- Пакетное редактирование CSV, XLSX, JSON и TXT с проверкой сохранности ключевых слов и защищённых фраз.
- Модельные варианты правок с собственным ключом OpenRouter, по запросу и с лимитом расходов.

## Быстрый старт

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

<details>
<summary>English summary</summary>

Neurotext Checker is a Russian editorial style checker with explainable rules, local browser UI, CLI, structured input, batch editing, REST API and MCP. The default workflow is offline and requires no API key. Run `python -m pip install .` and `python -m neurotext_checker --serve`. For an authenticated self-hosted server, install `requirements-cloud.txt`, set a private `NEUROTEXT_API_TOKEN` and run `python -m neurotext_checker.cloud`. Optional model suggestions use your own OpenRouter key, with per-request consent and budget limits.

</details>
