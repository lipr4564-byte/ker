"""
Логгирование действий в чат, файл и консоль
"""

import html
import logging
import os
from datetime import datetime
from logging.handlers import RotatingFileHandler
from aiogram import Bot
from config import LOG_CHAT_ID, DATA_DIR, LOG_FILE

os.makedirs(DATA_DIR, exist_ok=True)
_log_dir = os.path.dirname(LOG_FILE)
if _log_dir:
    os.makedirs(_log_dir, exist_ok=True)

_root_logger = logging.getLogger()
if not _root_logger.handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            RotatingFileHandler(
                LOG_FILE,
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            ),
            logging.StreamHandler(),
        ],
    )

log = logging.getLogger("ROE_Bot")


def _ts() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def _user_line(user_id: int, username: str, full_name: str) -> str:
    safe_name = _esc(full_name)
    safe_username = f"@{_esc(username)}" if username else "нет"
    return f"👤 <code>{safe_name}</code> | {safe_username} | ID: <code>{user_id}</code>"


async def send_log(bot: Bot, text: str):
    """Отправить лог в группу логов"""
    try:
        await bot.send_message(
            chat_id=LOG_CHAT_ID,
            text=f"📋 <b>[Лог]</b> <code>{_ts()}</code>\n\n{text}",
            parse_mode="HTML",
        )
    except Exception as e:
        log.error(f"Ошибка отправки лога: {e}")


async def log_start(bot: Bot, user_id: int, username: str, full_name: str):
    msg = (
        f"🟢 <b>Запуск бота</b>\n"
        f"{_user_line(user_id, username, full_name)}"
    )
    log.info(f"START: {full_name} (@{username}) [{user_id}]")
    await send_log(bot, msg)


async def log_registration(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    slot_name: str,
    slot_type: str,
):
    msg = (
        f"✅ <b>Регистрация</b>\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"📍 Слот: <b>{_esc(slot_name)}</b> ({_esc(slot_type)})"
    )
    log.info(f"REG: {full_name} (@{username}) [{user_id}] -> {slot_name} ({slot_type})")
    await send_log(bot, msg)


async def log_unregister(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    slot_name: str,
    by_admin: bool = False,
):
    who = "Администратором" if by_admin else "Игроком"
    msg = (
        f"🔴 <b>Снятие с позиции</b> ({who})\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"📍 Слот: <b>{_esc(slot_name)}</b>"
    )
    log.info(f"UNREG: {full_name} (@{username}) [{user_id}] from {slot_name} (admin={by_admin})")
    await send_log(bot, msg)


async def log_year_change(bot: Bot, admin_id: int, old_year: int, new_year: int):
    msg = (
        f"📅 <b>Смена года</b>\n"
        f"Admin ID: <code>{admin_id}</code>\n"
        f"Год: <code>{old_year}</code> → <code>{new_year}</code>"
    )
    log.info(f"YEAR CHANGE: {old_year} -> {new_year} by {admin_id}")
    await send_log(bot, msg)


async def log_broadcast(bot: Bot, admin_id: int, text: str, count: int):
    preview = _esc((text or "")[:100])
    msg = (
        f"📢 <b>Рассылка</b>\n"
        f"Admin ID: <code>{admin_id}</code>\n"
        f"Текст: {preview}...\n"
        f"Отправлено: <code>{count}</code> пользователям"
    )
    log.info(f"BROADCAST by {admin_id}: {count} users")
    await send_log(bot, msg)


async def log_relocation_request(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    from_slot: str,
    to_slot: str,
    count: int,
):
    msg = (
        f"⚠️ <b>Запрос на пересадку (лимит превышен)</b>\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"📍 С: <b>{_esc(from_slot)}</b>\n"
        f"📍 На: <b>{_esc(to_slot)}</b>\n"
        f"🔄 Пересадок: <code>{count}</code>"
    )
    log.info(f"RELOC REQUEST: {full_name} [{user_id}] from {from_slot} to {to_slot} (count={count})")
    await send_log(bot, msg)


async def log_superpower_request(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    slot_name: str,
):
    msg = (
        f"👑 <b>Запрос на сверхдержаву</b>\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"🌍 Страна: <b>{_esc(slot_name)}</b>"
    )
    log.info(f"SUPERPOWER REQUEST: {full_name} [{user_id}] -> {slot_name}")
    await send_log(bot, msg)


async def log_other_request(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    formation: str,
):
    msg = (
        f"🌐 <b>Запрос на иное движение</b>\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"📝 Формирование: <b>{_esc(formation)}</b>"
    )
    log.info(f"OTHER REQUEST: {full_name} [{user_id}] -> {formation}")
    await send_log(bot, msg)


async def log_subordinate_request(
    bot: Bot,
    user_id: int,
    username: str,
    full_name: str,
    slot_name: str,
    slot_type: str,
    parent_name: str,
    approver_id: int,
):
    msg = (
        f"🛡 <b>Запрос на подчинённый слот</b>\n"
        f"{_user_line(user_id, username, full_name)}\n"
        f"📍 Слот: <b>{_esc(slot_name)}</b> ({_esc(slot_type)})\n"
        f"🌍 Страна: <b>{_esc(parent_name)}</b>\n"
        f"🔑 Проверяющий ID: <code>{approver_id}</code>"
    )
    log.info(
        f"SUBORDINATE REQUEST: {full_name} [{user_id}] -> {slot_name} ({slot_type}) "
        f"parent={parent_name} approver={approver_id}"
    )
    await send_log(bot, msg)
