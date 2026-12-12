"""Сборка PDF-отчёта из HTML-шаблона Jinja2."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape

from utils.logging_config import get_logger

log = get_logger("report.pdf")

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = ROOT / "templates"
REPORTS_DIR = ROOT / "reports"

_NEGATIVE = (
    "негатив",
    "раздраж",
    "злой",
    "злит",
    "злость",
    "недоволь",
    "напряж",
    "frustrated",
    "angry",
    "negative",
    "upset",
)
_POSITIVE = (
    "позитив",
    "положительн",
    "доволен",
    "довольн",
    "спокойн",
    "благодар",
    "заинтерес",
    "сотруднич",
    "positive",
    "happy",
    "satisfied",
)


class PdfGeneratorError(RuntimeError):
    """Ошибка рендера шаблона или записи PDF."""


def generate_pdf(report_data: dict, reports_dir: Path | None = None) -> Path:
    """Подставляет данные в шаблон и сохраняет PDF в папку reports."""
    output_dir = Path(reports_dir) if reports_dir else REPORTS_DIR
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PdfGeneratorError(f"Не удалось подготовить папку отчётов: {exc}") from exc

    now = datetime.now()
    context = {
        "client_name": report_data.get("client_name", "Не указано"),
        "topic": report_data.get("topic", "Не указано"),
        "main_request": report_data.get("main_request", "Не указано"),
        "mood": report_data.get("mood", "Не указано"),
        "desired_timeline": report_data.get("desired_timeline", "Не указано"),
        "desired_cost": report_data.get("desired_cost", "Не указано"),
        "product_requirement_items": _steps(report_data.get("product_requirements", "")),
        "next_steps_items": _steps(report_data.get("next_steps", "")),
        "mood_tone": _mood_tone(str(report_data.get("mood", ""))),
        "generated_at": now.strftime("%d.%m.%Y %H:%M"),
        "report_id": now.strftime("RPT-%Y%m%d-%H%M"),
    }

    log.info("Сборка HTML для клиента «%s»", context["client_name"])
    try:
        if not (TEMPLATES_DIR / "report_template.html").is_file():
            raise PdfGeneratorError(
                f"Шаблон не найден: {TEMPLATES_DIR / 'report_template.html'}"
            )
        env = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR),
            autoescape=select_autoescape(["html"]),
        )
        html = env.get_template("report_template.html").render(**context)
    except PdfGeneratorError:
        raise
    except TemplateNotFound as exc:
        raise PdfGeneratorError(f"Шаблон не найден: {exc.name}") from exc
    except Exception as exc:
        raise PdfGeneratorError(f"Не удалось собрать HTML: {exc}") from exc
    if not html.strip():
        raise PdfGeneratorError("Шаблон собрался в пустой HTML.")

    destination = _unique_pdf_path(output_dir, now)
    log.info("Запись PDF: %s", destination.name)
    try:
        from weasyprint import HTML
    except ImportError as exc:
        raise PdfGeneratorError(
            "Пакет weasyprint не установлен или не хватает системных библиотек "
            "Pango/GTK. На Windows установите GTK3 Runtime и выполните "
            "pip install -r requirements.txt."
        ) from exc
    except OSError as exc:
        raise PdfGeneratorError(
            "WeasyPrint не смог загрузить системные библиотеки (Pango/Cairo). "
            "На Windows нужен GTK3 Runtime, после установки перезапустите терминал."
        ) from exc

    try:
        HTML(string=html, base_url=str(TEMPLATES_DIR)).write_pdf(destination)
    except OSError as exc:
        raise PdfGeneratorError(
            "Не удалось создать PDF. Проверьте, что установлены библиотеки WeasyPrint "
            f"(Pango/Cairo/GTK): {exc}"
        ) from exc
    except Exception as exc:
        raise PdfGeneratorError(f"Не удалось создать PDF: {exc}") from exc

    if not destination.is_file() or destination.stat().st_size == 0:
        raise PdfGeneratorError(f"PDF не записан: {destination.name}")

    log.info("PDF сохранён, %s байт", destination.stat().st_size)
    return destination


def _steps(raw: str) -> list[str]:
    text = (raw or "").strip()
    if not text or text == "Не указано":
        return ["Не указано"]
    lines = [re.sub(r"^[\-\*\u2022]\s*", "", line).strip() for line in text.splitlines()]
    items = [line for line in lines if line]
    return items or [text]


def _mood_tone(mood: str) -> str:
    value = mood.lower()
    if any(token in value for token in _NEGATIVE):
        return "negative"
    if any(token in value for token in _POSITIVE):
        return "positive"
    return "neutral"


def _unique_pdf_path(directory: Path, moment: datetime) -> Path:
    candidate = directory / f"report_{moment.strftime('%Y-%m-%d_%H-%M')}.pdf"
    if not candidate.exists():
        return candidate
    precise = directory / f"report_{moment.strftime('%Y-%m-%d_%H-%M-%S')}.pdf"
    if not precise.exists():
        return precise
    index = 2
    while True:
        numbered = directory / f"report_{moment.strftime('%Y-%m-%d_%H-%M-%S')}_{index}.pdf"
        if not numbered.exists():
            return numbered
        index += 1
