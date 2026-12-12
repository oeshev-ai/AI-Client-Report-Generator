"""Разбор транскрибации диалога через AITunnel, OpenAI или Claude."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from utils.logging_config import get_logger

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)
log = get_logger("report.ai")

REQUIRED_FIELDS = (
    "client_name",
    "topic",
    "main_request",
    "mood",
    "desired_timeline",
    "desired_cost",
    "product_requirements",
    "next_steps",
)

LIST_FIELDS = ("product_requirements", "next_steps")

SYSTEM_PROMPT = """Ты аналитик клиентских диалогов. По транскрибации составь структурированный отчёт.
Верни только JSON-объект без пояснений и без markdown. Ровно эти ключи:
- client_name: имя клиента. Если имени нет, напиши "Не указано".
- topic: короткая тема разговора.
- main_request: основной запрос клиента, 2–4 предложения.
- mood: настроение и тон клиента, коротко и по делу.
- desired_timeline: желаемые сроки из диалога, как их назвал клиент.
- desired_cost: озвученная стоимость, бюджет или ценовой ориентир.
- product_requirements: что точно должно быть в итоговом продукте и основные пожелания.
  Каждый пункт с новой строки и начинается с "- ".
  Если клиент явно отказался от чего-то, добавь пункт "Не нужно: ...".
- next_steps: конкретные следующие шаги для менеджера.
  Каждый шаг с новой строки и начинается с "- ".

Пиши значения на языке транскрибации.
Не выдумывай факты, имена, суммы и сроки, которых нет в тексте.
Если поле нельзя заполнить по диалогу, напиши "Не указано"."""


class AIProcessorError(RuntimeError):
    """Ошибка обращения к модели или разбора её ответа."""


def process_dialog_with_ai(text: str) -> dict:
    """Передаёт транскрибацию модели и возвращает поля отчёта."""
    transcript = (text or "").strip()
    if not transcript:
        raise AIProcessorError("Транскрибация пустая.")

    provider = os.getenv("AI_PROVIDER", "aitunnel").strip().lower()
    log.info("Разбор диалога: провайдер %s, %s символов", provider, len(transcript))
    if provider == "mock":
        payload = _mock_report(transcript)
    elif provider == "anthropic":
        payload = _call_anthropic(transcript)
    elif provider == "aitunnel":
        payload = _call_aitunnel(transcript)
    elif provider == "openai":
        payload = _call_openai(transcript)
    else:
        raise AIProcessorError(
            "AI_PROVIDER должен быть aitunnel, openai, anthropic или mock."
        )

    report = _normalize_report(payload)
    log.info("Диалог разобран: клиент «%s», тема «%s»", report["client_name"], report["topic"])
    return report


def _call_aitunnel(transcript: str) -> dict:
    api_key = os.getenv("AITUNNEL_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise AIProcessorError(
            "Не задан ключ AITunnel. Укажите AITUNNEL_API_KEY или OPENAI_API_KEY в файле .env."
        )

    base_url = os.getenv("AITUNNEL_BASE_URL", "https://api.aitunnel.ru/v1/").strip()
    base_url = base_url or "https://api.aitunnel.ru/v1/"
    model = (
        os.getenv("AITUNNEL_MODEL", "").strip()
        or os.getenv("OPENAI_MODEL", "").strip()
        or "gpt-4o-mini"
    )
    return _call_chat_completions(
        transcript,
        api_key=api_key,
        base_url=base_url,
        model=model,
        label="AITunnel",
        max_tokens=1400,
    )


def _call_openai(transcript: str) -> dict:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise AIProcessorError(
            "Не задан OPENAI_API_KEY. Добавьте ключ в файл .env."
        )

    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
    return _call_chat_completions(
        transcript,
        api_key=api_key,
        base_url=base_url,
        model=model,
        label="OpenAI",
    )


def _call_chat_completions(
    transcript: str,
    *,
    api_key: str,
    base_url: str | None,
    model: str,
    label: str,
    max_tokens: int | None = None,
) -> dict:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise AIProcessorError(
            "Пакет openai не установлен. Выполните: pip install -r requirements.txt"
        ) from exc

    client_kwargs = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    client = OpenAI(**client_kwargs)

    request = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": transcript},
        ],
    }
    if max_tokens is not None:
        request["max_tokens"] = max_tokens

    target = base_url or "https://api.openai.com/v1"
    log.info("Запрос к %s: модель %s, адрес %s", label, model, target)
    try:
        response = _create_json_completion(client, request)
    except Exception as exc:
        raise AIProcessorError(f"{label} не ответил: {_public_error(exc)}") from exc

    if not getattr(response, "choices", None):
        raise AIProcessorError(f"{label} вернул пустой ответ.")
    content = response.choices[0].message.content or ""
    if not content.strip():
        raise AIProcessorError(f"{label} вернул пустой текст.")
    log.info("Ответ %s получен, %s символов", label, len(content))
    return _parse_json(content)


def _create_json_completion(client, request: dict):
    """Просит JSON. Если прокси не принимает response_format, повторяет без него."""
    try:
        return client.chat.completions.create(
            response_format={"type": "json_object"},
            **request,
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status not in (400, 422):
            raise
        log.warning(
            "Сервис не принял response_format (HTTP %s), повтор без него",
            status,
        )
        return client.chat.completions.create(**request)


def _public_error(exc: Exception) -> str:
    """Короткий текст ошибки без заголовков и ключа, если SDK их приложил."""
    status = getattr(exc, "status_code", None)
    message = str(exc).splitlines()[0].strip()
    if len(message) > 300:
        message = message[:300] + "…"
    if status:
        return f"HTTP {status}: {message}"
    return message or exc.__class__.__name__


def _call_anthropic(transcript: str) -> dict:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise AIProcessorError(
            "Не задан ANTHROPIC_API_KEY. Добавьте ключ в файл .env "
            "и установите AI_PROVIDER=anthropic."
        )

    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise AIProcessorError(
            "Пакет anthropic не установлен. Выполните: pip install -r requirements.txt"
        ) from exc

    model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5").strip() or "claude-sonnet-4-5"
    client = Anthropic(api_key=api_key)
    log.info("Запрос к Claude: модель %s", model)
    try:
        message = client.messages.create(
            model=model,
            max_tokens=1200,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": transcript}],
        )
    except Exception as exc:
        raise AIProcessorError(f"Claude не ответил: {_public_error(exc)}") from exc

    parts = [block.text for block in message.content if getattr(block, "text", None)]
    content = "\n".join(parts).strip()
    if not content:
        raise AIProcessorError("Claude вернул пустой текст.")
    log.info("Ответ Claude получен, %s символов", len(content))
    return _parse_json(content)


def _parse_json(content: str) -> dict:
    raw = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIProcessorError("Модель вернула не JSON.") from exc
    if not isinstance(data, dict):
        raise AIProcessorError("Модель вернула JSON, но это не объект.")
    return data


def _normalize_report(data: dict) -> dict:
    missing = [field for field in REQUIRED_FIELDS if not str(data.get(field, "")).strip()]
    if missing:
        log.warning("В ответе модели нет полей: %s. Подставлено «Не указано»", ", ".join(missing))

    report = {}
    for field in REQUIRED_FIELDS:
        value = data.get(field, "")
        if isinstance(value, list):
            lines = []
            for item in value:
                piece = str(item).strip()
                if not piece:
                    continue
                lines.append(piece if piece.startswith("-") else f"- {piece}")
            value = "\n".join(lines)
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False)
        else:
            value = "" if value is None else str(value)
        value = value.strip()
        report[field] = value or "Не указано"

    for field in LIST_FIELDS:
        report[field] = _as_bullet_list(report[field])
    return report


def _as_bullet_list(value: str) -> str:
    if value == "Не указано" or value.lstrip().startswith("-"):
        return value
    lines = [line.strip(" •-\t") for line in value.splitlines() if line.strip()]
    if len(lines) > 1:
        return "\n".join(f"- {line}" for line in lines)
    return value


def _mock_report(transcript: str) -> dict:
    """Локальная заглушка, чтобы проверить шаблон и PDF без API."""
    lowered = transcript.lower()
    client_name = "Не указано"
    name_match = re.search(
        r"(?:это|я)\s+([А-ЯA-Z][а-яa-zё]+(?:\s+[А-ЯA-Z][а-яa-zё]+)?)",
        transcript,
    )
    if name_match:
        client_name = name_match.group(1)

    if any(word in lowered for word in ("спасибо", "положительно", "отлично", "давайте")):
        mood = "Спокойный, заинтересованный, настроен на сотрудничество"
    elif any(word in lowered for word in ("жалоб", "ужас", "злит", "недоволь")):
        mood = "Напряжённый, клиент недоволен текущей ситуацией"
    else:
        mood = "Нейтральный деловой тон"

    topic_line = next((line.strip() for line in transcript.splitlines() if line.strip()), "Диалог с клиентом")
    return {
        "client_name": client_name,
        "topic": "Разбор клиентского диалога",
        "main_request": topic_line[:400],
        "mood": mood,
        "desired_timeline": _mock_timeline(transcript),
        "desired_cost": _mock_cost(transcript),
        "product_requirements": _mock_requirements(transcript),
        "next_steps": "- Уточнить детали запроса\n- Согласовать следующий контакт с клиентом\n- Зафиксировать договорённости в CRM",
    }


def _mock_timeline(transcript: str) -> str:
    patterns = (
        r"(до\s+[^.!\n]{3,80}?(?:декабр\w*|январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|праздник\w*))",
        r"(край\s*[—\-:]?\s*[^.!\n]{3,60})",
        r"(за\s+\d+\s*(?:дн\w*|недел\w*|месяц\w*))",
        r"(срок\w*[^.!\n]{0,60})",
    )
    for pattern in patterns:
        match = re.search(pattern, transcript, flags=re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip(" .")
    return "Не указано"


def _mock_cost(transcript: str) -> str:
    patterns = (
        r"((?:бюджет|ориентир|стоимость|цена)[^.!\n]{0,80}?\d[\d\s]*\s*(?:тыс\w*|тысяч\w*|руб\w*|₽|k)?)",
        r"(до\s+\d[\d\s]*\s*(?:тыс\w*|тысяч\w*|руб\w*|₽))",
    )
    for pattern in patterns:
        match = re.search(pattern, transcript, flags=re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip(" .")
    return "Не указано"


def _mock_requirements(transcript: str) -> str:
    lowered = transcript.lower()
    catalog = (
        ("адаптивн", "Адаптивный сайт"),
        ("каталог", "Каталог"),
        ("форм", "Форма заявки"),
        ("telegram", "Уведомление в Telegram"),
        ("телеграм", "Уведомление в Telegram"),
        ("фото", "Фотографии"),
        ("прайс", "Понятный прайс"),
        ("скорост", "Скорость"),
    )
    items = [label for token, label in catalog if token in lowered]
    if "кабинет" in lowered and any(word in lowered for word in ("не нуж", "не надо", "без ")):
        items.append("Не нужно: личные кабинеты")
    if not items:
        return "- Уточнить состав итогового продукта"
    return "\n".join(f"- {item}" for item in items)
