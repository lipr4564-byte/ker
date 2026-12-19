"""
Главный файл бота Rise of Europe
"""

import asyncio
import os

from aiogram import Bot, Dispatcher, Router, BaseMiddleware
from aiogram.types import Message, CallbackQuery, ChatMemberUpdated
from aiogram.filters import ChatMemberUpdatedFilter
from aiogram.filters.chat_member_updated import MEMBER, LEFT, KICKED
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from aiogram.utils.callback_answer import CallbackAnswerMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import BOT_TOKEN, GROUP_ID, OWNER_ID, DATA_DIR, REQUEST_TTL_HOURS
from database import (
    get_db, get_current_year,
    get_user_registration,
    get_registrations,
    unregister_slot,
    get_bot_status,
    is_user_banned,
    cleanup_expired_requests,
)
from data_loader import find_slot_by_key, find_parent_country, get_data_year
from start import router as start_router
from registration import router as reg_router, update_reg_message
from admin import router as admin_router
from logger import log, send_log, _esc
from premium_emoji import pe

try:
    from wipe import router as wipe_router, wipe_scheduler
except ImportError:
    wipe_router = None
    wipe_scheduler = None
    log.warning("wipe.py не найден, планировщик вайпа отключён")


# ===================== MIDDLEWARE ДЛЯ СТАТУСА И БАНОВ =====================

class BotStatusMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user_id = None

        if isinstance(event, (Message, CallbackQuery)) and event.from_user:
            user_id = event.from_user.id
        else:
            return await handler(event, data)

        # Владелец всегда пропускается
        if user_id == OWNER_ID:
            return await handler(event, data)

        # Проверка бана
        current = get_db()
        if is_user_banned(user_id, data=current):
            if isinstance(event, Message):
                await event.answer(
                    "⛔ <b>Вы заблокированы и не можете пользоваться ботом.</b>",
                    parse_mode="HTML",
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("⛔ Вы заблокированы.", show_alert=True)
            return

        # Проверка статуса техобслуживания
        if current["bot_status"] == "off":
            log.info(f"⛔ Блокируем событие от {user_id}, статус OFF")
            if isinstance(event, Message):
                await event.answer(
                    "🔧 <b>Бот временно отключён на техническое обслуживание.</b>\n\nМы скоро вернёмся!",
                    parse_mode="HTML",
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("🔧 Бот на техобслуживании", show_alert=True)
            return

        return await handler(event, data)


# ===================== РОУТЕР ВЫХОДА =====================

leave_router = Router()


def _find_active_subordinates(parent_slot_key: str, data_year: int) -> list[dict]:
    """Найти активные МО/Вице/ЧВК, привязанные к указанной стране."""
    subs = []
    for slot_key, reg in get_registrations().items():
        if reg.get("slot_type") == "pmc" and reg.get("contract") == parent_slot_key:
            subs.append(reg)
            continue
        if reg.get("slot_type") not in ("mo", "vice"):
            continue
        slot = find_slot_by_key(slot_key)
        if not slot:
            continue
        parent = find_parent_country(slot, data_year)
        if parent and parent.get("key") == parent_slot_key:
            subs.append(reg)
    return subs


@leave_router.chat_member(
    ChatMemberUpdatedFilter(member_status_changed=MEMBER >> (LEFT | KICKED))
)
async def on_user_left(event: ChatMemberUpdated, bot: Bot):
    if event.chat.id != GROUP_ID:
        return

    user = event.new_chat_member.user
    user_id = user.id
    username = user.username or ""
    full_name = user.full_name or str(user_id)
    status = event.new_chat_member.status
    action = "вышел" if status == "left" else "был кикнут"

    reg = get_user_registration(user_id)

    if reg:
        slot_key = reg["slot_key"]
        slot_name = reg["slot_name"]
        slot_flag = reg.get("slot_flag", "")
        slot_type = reg.get("slot_type", "")
        year = get_current_year()
        data_year = get_data_year(year)
        subs = _find_active_subordinates(slot_key, data_year) if slot_type in ("country", "superpower") else []

        unregister_slot(slot_key)
        await update_reg_message(bot, year)

        sub_note = ""
        if subs:
            sub_lines = [
                f"• {_esc(s.get('slot_flag', '🏳️'))} {_esc(s.get('slot_name', '?'))} "
                f"({('@' + _esc(s['username'])) if s.get('username') else _esc(s.get('full_name', s.get('user_id', '?')))})"
                for s in subs
            ]
            sub_note = "\n\n⚠️ <b>Остались активные подчинённые слоты:</b>\n" + "\n".join(sub_lines)
            log.warning(
                f"LEAVE RULER WITH SUBS: {full_name} [{user_id}] ({slot_name}), "
                f"subordinates={len(subs)}"
            )
            for s in subs:
                sub_uid = s.get("user_id")
                if not sub_uid or sub_uid == user_id:
                    continue
                is_pmc = s.get("slot_type") == "pmc"
                note = (
                    f"{pe('⚠️')} <b>Глава страны покинул группу</b>\n\n"
                    f"<blockquote>{_esc(slot_flag)} <b>{_esc(slot_name)}</b>\n"
                    f"{'Контракт с вашей ЧВК расторгнут, позиция ЧВК сохранена.' if is_pmc else 'Ваша позиция остаётся за вами, но страна сейчас без правителя.'}</blockquote>"
                )
                try:
                    await bot.send_message(sub_uid, note, parse_mode="HTML")
                except Exception as exc:
                    log.warning(f"Не удалось уведомить подчинённого {sub_uid}: {exc}")

        log.info(
            f"LEAVE+UNREG: {full_name} (@{username}) [{user_id}] "
            f"статус={status} слот={slot_name}"
        )

        await send_log(
            bot,
            f"🚪 <b>Выход из группы</b>\n\n"
            f"👤 <code>{_esc(full_name)}</code> | {'@' + _esc(username) if username else 'нет'} | "
            f"ID: <code>{user_id}</code>\n"
            f"Статус: {action}\n"
            f"📍 Снят с: <b>{_esc(slot_flag)} {_esc(slot_name)}</b>"
            f"{sub_note}",
        )
    else:
        log.info(
            f"LEAVE: {full_name} (@{username}) [{user_id}] "
            f"статус={status} (не был зарегистрирован)"
        )
        await send_log(
            bot,
            f"🚪 <b>Выход из группы</b>\n\n"
            f"👤 <code>{_esc(full_name)}</code> | {'@' + _esc(username) if username else 'нет'} | "
            f"ID: <code>{user_id}</code>\n"
            f"Статус: {action}\n"
            f"📍 Регистрации не было",
        )


_wipe_task: asyncio.Task | None = None


# ===================== STARTUP =====================

async def on_startup(bot: Bot):
    global _wipe_task
    log.info("Бот запускается...")
    os.makedirs(DATA_DIR, exist_ok=True)

    expired = cleanup_expired_requests(REQUEST_TTL_HOURS)
    if expired:
        log.info(f"Очищено просроченных заявок: {expired}")

    if wipe_scheduler:
        _wipe_task = asyncio.create_task(wipe_scheduler(bot))
        log.info("Планировщик вайпа запущен")

    try:
        chat = await bot.get_chat(GROUP_ID)
        log.info(f"Группа найдена: {chat.title} (ID: {GROUP_ID})")
    except Exception as e:
        log.error(f"Не удалось подключиться к группе {GROUP_ID}: {e}")

    status = get_bot_status()
    log.info(f"Статус бота при старте: {status}")

    if status == "on":
        year = get_current_year()
        await update_reg_message(bot, year)
    else:
        log.info("Бот запущен в режиме техобслуживания (выключен).")

    me = await bot.get_me()
    log.info(f"Бот @{me.username} запущен!")


# ===================== MAIN =====================

async def main():
    if not OWNER_ID:
        raise ValueError("Укажи OWNER_ID в .env для обработки заявок")
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN не задан!")

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    storage = MemoryStorage()
    dp = Dispatcher(storage=storage, events_isolation=SimpleEventIsolation())

    dp.message.middleware(BotStatusMiddleware())
    dp.callback_query.middleware(BotStatusMiddleware())
    dp.callback_query.middleware(CallbackAnswerMiddleware())

    dp.include_router(leave_router)
    dp.include_router(admin_router)
    if wipe_router:
        dp.include_router(wipe_router)
    dp.include_router(start_router)
    dp.include_router(reg_router)

    dp.startup.register(on_startup)

    log.info("Запуск polling...")

    try:
        await dp.start_polling(
            bot,
            allowed_updates=["message", "callback_query", "chat_member"],
            drop_pending_updates=True,
        )
    finally:
        if _wipe_task and not _wipe_task.done():
            _wipe_task.cancel()
            try:
                await _wipe_task
            except asyncio.CancelledError:
                pass
        await bot.session.close()
        log.info("Бот остановлен")


if __name__ == "__main__":
    asyncio.run(main())
