"""AI Client Report Generator.

Примеры:
  python main.py samples/sample_dialog.txt
  python main.py --text "Клиент: нужен перенос сайта на следующую неделю."
  python main.py
  python main.py --serve
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env", override=True)

from utils.ai_processor import AIProcessorError, process_dialog_with_ai
from utils.logging_config import get_logger
from utils.pdf_generator import PdfGeneratorError, generate_pdf

log = get_logger("report.main")
MAX_TRANSCRIPT_CHARS = 100_000


class TranscriptError(Exception):
    """Транскрибацию нельзя прочитать или она не подходит для отчёта."""


def read_transcript(path: Path | None, text: str | None) -> str:
    if text is not None:
        transcript = text.strip()
        log.info("Транскрибация из аргумента --text, %s символов", len(transcript))
        return _limit_transcript(transcript)
    if path is not None:
        return _limit_transcript(_read_transcript_file(path))
    transcript = _read_manual_input()
    log.info("Транскрибация введена вручную, %s символов", len(transcript))
    return _limit_transcript(transcript)


def _read_transcript_file(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise TranscriptError(f"Не удалось прочитать файл: {exc}") from exc
    if not raw.strip():
        raise TranscriptError(f"Файл пустой: {path}")

    transcript = _decode_transcript(raw)
    log.info("Прочитан файл %s, %s символов", path, len(transcript))
    return transcript


def _decode_transcript(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    raise TranscriptError("Файл не в кодировке UTF-8 или Windows-1251.")


def _limit_transcript(transcript: str) -> str:
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        raise TranscriptError(
            f"Транскрибация длиннее {MAX_TRANSCRIPT_CHARS} символов. Сократите текст."
        )
    return transcript


def _read_manual_input() -> str:
    print("Вставьте транскрибацию диалога.")
    print("В конце напишите END отдельной строкой (или Ctrl+Z и Enter в Windows).")
    lines: list[str] = []
    try:
        while True:
            line = input()
            if line.strip() == "END":
                break
            lines.append(line)
    except EOFError:
        pass
    return "\n".join(lines).strip()


def create_report(transcript: str) -> Path:
    log.info("Старт создания отчёта")
    data = process_dialog_with_ai(transcript)
    pdf_path = generate_pdf(data)
    relative = pdf_path.relative_to(ROOT).as_posix()
    log.info("Отчёт успешно создан: %s", relative)
    print(f"Отчёт успешно создан: {relative}")
    return pdf_path


def build_api():
    try:
        from flask import Flask, jsonify, request, send_file
    except ImportError as exc:
        raise SystemExit(
            "Flask не установлен. Выполните: pip install -r requirements.txt"
        ) from exc

    app = Flask(__name__)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.post("/api/report")
    def api_report():
        try:
            transcript = _transcript_from_request(request)
            transcript = _limit_transcript(transcript.strip())
        except TranscriptError as exc:
            log.warning("Запрос /api/report отклонён: %s", exc)
            return jsonify({"error": str(exc)}), 400

        if not transcript:
            log.warning("Запрос /api/report без текста диалога")
            return jsonify({"error": "Передайте текст диалога в поле text или файлом."}), 400

        log.info("Запрос /api/report, %s символов", len(transcript))
        try:
            data = process_dialog_with_ai(transcript)
            pdf_path = generate_pdf(data)
        except (AIProcessorError, PdfGeneratorError) as exc:
            log.error("Запрос /api/report не выполнен: %s", exc)
            return jsonify({"error": str(exc)}), 502
        except Exception:
            log.exception("Сбой обработки /api/report")
            return jsonify({"error": "Внутренняя ошибка сервера"}), 500

        relative = pdf_path.relative_to(ROOT).as_posix()
        log.info("Запрос /api/report выполнен: %s", relative)
        if request.args.get("download", "1") == "0":
            return jsonify({"status": "ok", "path": relative, "report": data})
        return send_file(pdf_path, as_attachment=True, download_name=pdf_path.name)

    return app


def _transcript_from_request(request) -> str:
    upload = request.files.get("file")
    if upload is not None and upload.filename:
        return _decode_transcript(upload.read())
    if request.is_json:
        body = request.get_json(silent=True) or {}
        return str(body.get("text") or "")
    return request.form.get("text", "")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Формирует PDF-отчёт по транскрибации диалога с клиентом."
    )
    parser.add_argument(
        "file",
        nargs="?",
        type=Path,
        help="Текстовый файл с транскрибацией",
    )
    parser.add_argument(
        "--text",
        help="Транскрибация строкой, без файла",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Запустить Flask API на http://127.0.0.1:5000",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.serve:
        try:
            app = build_api()
        except SystemExit:
            raise
        except Exception:
            log.exception("Не удалось запустить API")
            raise SystemExit(1) from None
        log.info("API запущен: http://%s:%s/api/report", args.host, args.port)
        print(f"API запущен: http://{args.host}:{args.port}/api/report")
        app.run(host=args.host, port=args.port, debug=False)
        return

    try:
        if args.file is not None and not args.file.is_file():
            raise TranscriptError(f"Файл не найден: {args.file}")
        transcript = read_transcript(args.file, args.text)
        if not transcript:
            raise TranscriptError("Транскрибация пустая. Передайте файл или текст.")
        create_report(transcript)
    except KeyboardInterrupt:
        log.warning("Остановлено пользователем")
        raise SystemExit(130) from None
    except (TranscriptError, AIProcessorError, PdfGeneratorError) as exc:
        log.error("%s", exc)
        raise SystemExit(1) from exc
    except Exception:
        log.exception("Непредвиденная ошибка")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
