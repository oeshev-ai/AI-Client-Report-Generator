# AI Client Report Generator

Программа собирает PDF-отчёт по транскрибации диалога с клиентом. Текст уходит в языковую модель, модель возвращает структурированный JSON, Jinja2 подставляет его в HTML-шаблон, WeasyPrint сохраняет PDF в папку `reports/`.

По умолчанию запросы идут через [AITunnel](https://aitunnel.ru/) — OpenAI-совместимый прокси. Можно переключиться на OpenAI, Claude или локальную заглушку без сети.

## Что попадает в отчёт

Модель заполняет поля только по тексту диалога. Если срока, суммы или имени в разговоре нет, в отчёте будет «Не указано».

| Поле | В PDF |
| --- | --- |
| `client_name` | Имя клиента |
| `topic` | Тема разговора |
| `main_request` | Основной запрос |
| `mood` | Настроение и тон |
| `desired_timeline` | Желаемые сроки |
| `desired_cost` | Стоимость или бюджет |
| `product_requirements` | Что должно быть в продукте, включая явные отказы клиента |
| `next_steps` | Следующие шаги для менеджера |

Файл называется `reports/report_2026-12-13_00-10.pdf`: дата и время с точностью до минуты. Если файл с таким именем уже есть, к имени добавляются секунды.

## Как это устроено

1. `main.py` читает транскрибацию из файла, аргумента `--text` или ручного ввода.
2. `utils/ai_processor.py`, функция `process_dialog_with_ai()`, отправляет текст модели и проверяет JSON.
3. `utils/pdf_generator.py` рендерит `templates/report_template.html` и записывает PDF.
4. В консоль выводится строка `Отчёт успешно создан: reports/report_….pdf`.

Те же шаги пишет журнал: в консоль и в `logs/app.log`. Ключ API в журнал не попадает.

## Структура проекта

```
AI Client Report Generator/
├── main.py                      # запуск из командной строки и Flask API
├── templates/
│   └── report_template.html     # HTML-шаблон отчёта
├── reports/                     # готовые PDF
├── samples/
│   └── sample_dialog.txt        # пример диалога
├── utils/
│   ├── ai_processor.py          # запрос к модели и разбор JSON
│   ├── pdf_generator.py         # HTML → PDF
│   └── logging_config.py       # журнал этапов
├── logs/
│   └── app.log                  # создаётся при первом запуске
├── .env                         # локальные ключи, в git не коммитится
├── .env.example                 # образец настроек без секретов
└── requirements.txt
```

## Требования

- Python 3.11 или новее
- Доступ к выбранному API и ключ провайдера
- Для PDF нужны библиотеки, которые использует WeasyPrint (Pango, Cairo, GTK). Если при запуске появляется ошибка про Pango/Cairo/GTK, установите [GTK3 Runtime для Windows](https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer) и откройте терминал заново


## Установка

В PowerShell из корня проекта:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Откройте `.env` и вставьте свой ключ вместо `sk-aitunnel-your-key`.

Если политика выполнения PowerShell не даёт активировать окружение:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Настройка `.env`

| Переменная | Назначение |
| --- | --- |
| `AI_PROVIDER` | `aitunnel`, `openai`, `anthropic` или `mock` |
| `AITUNNEL_BASE_URL` | Адрес AITunnel, обычно `https://api.aitunnel.ru/v1/` |
| `OPENAI_API_KEY` | Ключ AITunnel или OpenAI. Для AITunnel ключ начинается с `sk-aitunnel-` |
| `OPENAI_MODEL` | Модель для AITunnel и OpenAI. По умолчанию в примере — `gpt-4o-mini` |
| `AITUNNEL_API_KEY` | Необязательно. Если задан, используется вместо `OPENAI_API_KEY` |
| `AITUNNEL_MODEL` | Необязательно. Если задан, используется вместо `OPENAI_MODEL` |
| `ANTHROPIC_API_KEY` | Ключ Claude. Нужен только при `AI_PROVIDER=anthropic` |
| `ANTHROPIC_MODEL` | Модель Claude |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING` или `ERROR` |

`AI_PROVIDER=mock` не обращается к API. Этот режим нужен, чтобы проверить шаблон и PDF без ключа и без списания баланса. Текст в таком отчёте — упрощённая заглушка, а не разбор диалога моделью.

Файл `.env` указан в `.gitignore`. В репозиторий кладётся только `.env.example`.

## Запуск из командной строки

Активируйте `.venv`, затем выполните одну из команд.

Файл с диалогом:

```powershell
python main.py samples/sample_dialog.txt
```

Текст сразу в аргументе:

```powershell
python main.py --text "Клиент: нужен перенос сайта на следующую неделю. Бюджет до 80 тысяч."
```

Ручной ввод. После текста напишите `END` отдельной строкой. В Windows можно также закончить ввод сочетанием Ctrl+Z и Enter.

```powershell
python main.py
```

Файл читается в UTF-8 или Windows-1251. Пустой файл, отсутствующий путь и текст длиннее 100 000 символов завершают программу с кодом 1 и записью в журнал. Успешный запуск завершается с кодом 0.

Справка по аргументам:

```powershell
python main.py --help
```

## HTTP API

Сервер слушает только локальный адрес.

```powershell
python main.py --serve
```

По умолчанию это `http://127.0.0.1:5000`. Адрес и порт меняются флагами `--host` и `--port`.

Проверка, что сервер запущен:

```powershell
curl http://127.0.0.1:5000/health
```

Ответ: `{"status":"ok"}`.

Создать отчёт и скачать PDF. Тело запроса — JSON:

```powershell
curl -X POST http://127.0.0.1:5000/api/report -H "Content-Type: application/json" -d "{\"text\":\"Клиент Анна просит смету до пятницы. Бюджет 120 тысяч.\"}" --output report.pdf
```

Тот же адрес принимает поле формы `text` или файл в поле `file`.

Чтобы получить путь к PDF и разобранные поля, а не сам файл:

```text
POST /api/report?download=0
```

Пример ответа:

```json
{
  "status": "ok",
  "path": "reports/report_2026-12-13_00-10.pdf",
  "report": {
    "client_name": "Анна",
    "topic": "...",
    "main_request": "...",
    "mood": "...",
    "desired_timeline": "...",
    "desired_cost": "...",
    "product_requirements": "- ...",
    "next_steps": "- ..."
  }
}
```

Пустой запрос возвращает 400. Ошибка модели или сборки PDF возвращает 502 и поле `error`. Непредвиденный сбой возвращает 500 с текстом «Внутренняя ошибка сервера»; подробности остаются в `logs/app.log`.

## Журнал

Каждый запуск записывает этапы: чтение текста, провайдер и модель, получение ответа, сборка HTML, размер PDF. Уровень `INFO` достаточен для обычной работы. `DEBUG` подробнее, `ERROR` оставляет только сбои.

Файл журнала: `logs/app.log`. Он не коммитится.

## Частые ошибки

| Сообщение | Что сделать |
| --- | --- |
| Не задан ключ AITunnel | Впишите ключ в `OPENAI_API_KEY` или `AITUNNEL_API_KEY` |
| AITunnel не ответил | Проверьте баланс, имя модели и `AITUNNEL_BASE_URL`. Если `api.aitunnel.ru` недоступен, в документации AITunnel есть зеркало `https://ru-api.aitunnel.ru/v1/` |
| Модель вернула не JSON | Повторите запуск. Если ошибка остаётся, смените модель в `OPENAI_MODEL` |
| Файл не найден или пустой | Проверьте путь. Пример лежит в `samples/sample_dialog.txt` |
| Не удалось создать PDF, Pango/Cairo/GTK | Установите GTK3 Runtime и перезапустите терминал |
| Транскрибация длиннее 100 000 символов | Сократите текст перед отправкой |

Перед отправкой отчёта клиенту сверьте имена, суммы и сроки с исходной транскрибацией: эта же оговорка напечатана внизу PDF.
