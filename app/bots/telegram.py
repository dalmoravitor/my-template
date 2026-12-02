"""Optional Telegram adapter (python-telegram-bot v20+, `bot` extra).

Starts only when TELEGRAM_BOT_TOKEN is set. It runs *inside* the API process: the
FastAPI lifespan calls `start_bot()` on startup and `stop_bot()` on shutdown, and the bot
uses long polling (no public webhook needed). Handlers call `app.services` directly.

Commands:
    /start               help
    <any text>           sent to the LLM
    <CSV file>           uploaded as a dataset
    /treinar <column>    train on the last uploaded dataset, with <column> as target
    /prever {json}       predict one record (JSON object) with the last trained model

Per-chat state (last dataset/model) lives in memory: it resets on restart, which is fine
for a convenience adapter. Run a single process/worker when the bot is enabled, because
Telegram allows only one poller per token.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
from typing import Any

from app import services
from app.config import Settings, get_settings
from app.db import SessionLocal
from app.errors import AppError
from app.llm.client import get_llm_client

logger = logging.getLogger(__name__)

MAX_REPLY = 3500  # Telegram caps messages at 4096 characters
HELP = (
    "Hi! What I can do:\n"
    "- send any text: I answer with the LLM\n"
    "- send a .csv file: I store it as a dataset\n"
    "- /treinar <column>: train a model on the last CSV (target = column)\n"
    '- /prever {"col": value, ...}: predict with the last model'
)

# chat_id -> {"dataset_id": int, "columns": [...], "model_id": int}
CHAT_STATE: dict[int, dict[str, Any]] = {}


def _clip(text: str) -> str:
    return text if len(text) <= MAX_REPLY else text[:MAX_REPLY] + "…"


def guarded(handler):
    """Checks TELEGRAM_ALLOWED_IDS and turns errors into friendly replies."""

    @functools.wraps(handler)
    async def wrapper(update, context):
        allowed = get_settings().telegram_allowed_id_set
        user = update.effective_user
        if allowed and (user is None or user.id not in allowed):
            await update.message.reply_text("Sorry, you are not allowed to use this bot.")
            return
        try:
            await handler(update, context)
        except AppError as exc:
            await update.message.reply_text(_clip(f"Error: {exc.message}"))
        except Exception:
            logger.exception("Telegram handler failed")
            await update.message.reply_text("Something went wrong. Please try again.")

    return wrapper


# The service functions are synchronous (DB, sklearn, LLM SDKs), so they run in a
# worker thread with `asyncio.to_thread` to keep the event loop (and the API) responsive.


def _with_db(fn, *args):
    with SessionLocal() as db:
        return fn(db, *args)


@guarded
async def start(update, context) -> None:
    await update.message.reply_text(HELP)


@guarded
async def on_text(update, context) -> None:
    llm = get_llm_client()
    result = await asyncio.to_thread(services.complete_text, llm, update.message.text)
    await update.message.reply_text(_clip(result.text or "(empty answer)"))


@guarded
async def on_document(update, context) -> None:
    doc = update.message.document
    limit = get_settings().max_upload_bytes
    if doc.file_size and doc.file_size > limit:
        await update.message.reply_text(f"File too large (max {limit // 1024 // 1024} MB).")
        return
    tg_file = await context.bot.get_file(doc.file_id)
    content = bytes(await tg_file.download_as_bytearray())
    if len(content) > limit:
        await update.message.reply_text(f"File too large (max {limit // 1024 // 1024} MB).")
        return
    dataset = await asyncio.to_thread(
        _with_db, services.upload_csv, doc.file_name or "telegram.csv", content
    )
    columns = list(dataset.columns)
    CHAT_STATE.setdefault(update.effective_chat.id, {}).update(
        dataset_id=dataset.id, columns=columns
    )
    await update.message.reply_text(
        _clip(
            f"Dataset #{dataset.id}: {dataset.n_rows} rows.\nColumns: {', '.join(columns)}\n"
            "Train with /treinar <column>"
        )
    )


@guarded
async def train(update, context) -> None:
    state = CHAT_STATE.get(update.effective_chat.id, {})
    if "dataset_id" not in state:
        await update.message.reply_text("Send a CSV file first.")
        return
    if not context.args:
        await update.message.reply_text(f"Usage: /treinar <column>. Columns: {state['columns']}")
        return
    target = " ".join(context.args)
    await update.message.reply_text(f"Training on '{target}'…")
    model = await asyncio.to_thread(_with_db, services.train_model, state["dataset_id"], target)
    state["model_id"] = model.id
    best = model.metrics["models"][model.algorithm]
    keys = (
        ("accuracy", "f1_macro", "roc_auc")
        if model.task == "classification"
        else (
            "mae",
            "rmse",
            "r2",
        )
    )
    summary = ", ".join(f"{k}={best[k]:.3f}" for k in keys if k in best)
    await update.message.reply_text(
        f"Model #{model.id} ({model.task}, best: {model.algorithm})\n{summary}\n"
        f'Predict with /prever {{"{next(iter(model.feature_columns))}": ...}}'
    )


@guarded
async def predict(update, context) -> None:
    state = CHAT_STATE.get(update.effective_chat.id, {})
    if "model_id" not in state:
        await update.message.reply_text("Train a model first with /treinar <column>.")
        return
    raw = " ".join(context.args or [])
    try:
        record = json.loads(raw)
    except json.JSONDecodeError:
        await update.message.reply_text('Usage: /prever {"column": value, ...}')
        return
    records = record if isinstance(record, list) else [record]
    preds, probas = await asyncio.to_thread(
        _with_db, services.predict_records, state["model_id"], records
    )
    text = f"Prediction: {preds[0] if len(preds) == 1 else preds}"
    if probas:
        text += f"\nProbabilities: {probas[0]}"
    await update.message.reply_text(_clip(text))


def build_application(token: str):
    from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters

    application = ApplicationBuilder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(CommandHandler("treinar", train))
    application.add_handler(CommandHandler("prever", predict))
    application.add_handler(MessageHandler(filters.Document.FileExtension("csv"), on_document))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return application


async def start_bot(settings: Settings | None = None):
    """Start polling in the current event loop (called from the FastAPI lifespan).

    python-telegram-bot's `run_polling()` would block and own the event loop, so we use
    its lower-level lifecycle methods instead, as its docs suggest for this case.
    """
    settings = settings or get_settings()
    application = build_application(settings.telegram_bot_token)
    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    logger.info("Telegram bot started (polling)")
    return application


async def stop_bot(application) -> None:
    await application.updater.stop()
    await application.stop()
    await application.shutdown()
    logger.info("Telegram bot stopped")
