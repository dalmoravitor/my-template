"""Telegram handlers tested with fake Update/Context objects and mocked services."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import services
from app.bots import telegram as bot
from app.config import get_settings
from app.errors import AppError
from app.llm.client import LLMResult


def make_update(text: str = "", user_id: int = 1, chat_id: int = 10, document=None):
    message = SimpleNamespace(text=text, document=document, reply_text=AsyncMock())
    return SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=user_id),
        effective_chat=SimpleNamespace(id=chat_id),
    )


def make_context(args=None, file_bytes: bytes = b""):
    tg_file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(file_bytes)))
    return SimpleNamespace(
        args=args or [], bot=SimpleNamespace(get_file=AsyncMock(return_value=tg_file))
    )


def replies(update) -> list[str]:
    return [c.args[0] for c in update.message.reply_text.call_args_list]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _reset():
    bot.CHAT_STATE.clear()
    yield
    bot.CHAT_STATE.clear()
    get_settings.cache_clear()


def test_start_shows_help():
    update = make_update()
    run(bot.start(update, make_context()))
    assert "/treinar" in replies(update)[0]


def test_text_goes_to_llm(monkeypatch):
    calls = []

    def fake_complete(llm, prompt, *a, **kw):
        calls.append(prompt)
        return LLMResult("answer!")

    monkeypatch.setattr(services, "complete_text", fake_complete)
    update = make_update("what is 2+2?")
    run(bot.on_text(update, make_context()))
    assert calls == ["what is 2+2?"]
    assert replies(update) == ["answer!"]


def test_csv_upload_train_predict_flow(monkeypatch):
    dataset = SimpleNamespace(id=7, n_rows=3, columns={"a": "int64", "y": "int64"})
    model = SimpleNamespace(
        id=3,
        task="classification",
        algorithm="random_forest",
        metrics={"models": {"random_forest": {"accuracy": 0.9, "f1_macro": 0.8}}},
        feature_columns={"a": "int64"},
    )
    seen = {}
    monkeypatch.setattr(
        services, "upload_csv", lambda db, name, content: seen.update(csv=content) or dataset
    )
    monkeypatch.setattr(
        services, "train_model", lambda db, ds, target: seen.update(train=(ds, target)) or model
    )
    monkeypatch.setattr(
        services,
        "predict_records",
        lambda db, mid, recs: seen.update(pred=(mid, recs)) or ([1], [{"0": 0.2, "1": 0.8}]),
    )

    doc = SimpleNamespace(file_id="f1", file_name="d.csv", file_size=10)
    update = make_update(document=doc)
    run(bot.on_document(update, make_context(file_bytes=b"a,y\n1,0\n")))
    assert seen["csv"] == b"a,y\n1,0\n"
    assert "Dataset #7" in replies(update)[0]

    update = make_update()
    run(bot.train(update, make_context(args=["y"])))
    assert seen["train"] == (7, "y")
    assert "Model #3" in replies(update)[-1]

    update = make_update()
    run(bot.predict(update, make_context(args=['{"a":', "1}"])))
    assert seen["pred"] == (3, [{"a": 1}])
    assert "Prediction: 1" in replies(update)[0]


def test_train_without_dataset():
    update = make_update()
    run(bot.train(update, make_context(args=["y"])))
    assert "CSV" in replies(update)[0]


def test_service_errors_become_replies(monkeypatch):
    def boom(*a, **kw):
        raise AppError("x", "bad things", 422)

    monkeypatch.setattr(services, "complete_text", boom)
    update = make_update("hi")
    run(bot.on_text(update, make_context()))
    assert replies(update) == ["Error: bad things"]


def test_allowed_ids_are_enforced(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "42, 43")
    get_settings.cache_clear()
    blocked = make_update(user_id=1)
    run(bot.start(blocked, make_context()))
    assert "not allowed" in replies(blocked)[0]
    ok = make_update(user_id=42)
    run(bot.start(ok, make_context()))
    assert "/treinar" in replies(ok)[0]


def test_build_application_registers_handlers():
    app = bot.build_application("123456:TEST-TOKEN")
    assert len(app.handlers[0]) == 6
