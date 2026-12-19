"""
Обработчик команды /wipe — планировщик вайпов и переиспользуемая рассылка
"""

import asyncio
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Awaitable, Callable, Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import Message

from config import OWNER_ID, TIMEZONE_OFFSET_HOURS
from data_loader import reload_caches
from database import (
    cancel_wipe,
    clear_conquered_slots,
    clear_requests,
    get_all_users,
    get_current_year,
    get_planned_wipe,
    mark_wipe_executed,
    mark_wipe_notified,
    set_planned_wipe,
    set_registration_open,
    set_year,
    wipe_all_registrations,
)
from logger import log
from premium_emoji import pe

router = Router()

MSK_TZ = timezone(timedelta(hours=TIMEZONE_OFFSET_HOURS))
DATE_FMT = "%d.%m.%Y %H:%M"


def esc(text: str) -> str:
    return escape(str(text))


def _now_msk() -> datetime:
    """Текущее время в часовом поясе МСК (timezone-aware)."""
    return datetime.now(MSK_TZ)


def _parse_planned_dt(dt_str: str) -> datetime:
    """Распарсить строку даты/времени вайпа как timezone-aware время МСК."""
    naive = datetime.strptime(dt_str.strip(), DATE_FMT)
    return naive.replace(tzinfo=MSK_TZ)


def _format_time_left(total_seconds: float) -> str:
    total_minutes = max(0, int(total_seconds // 60))
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours > 0:
        return f"{hours}ч {minutes}м"
    return f"{minutes} минут"


async def broadcast_text(
    bot: Bot,
    text: str,
    delay: float = 0.05,
    parse_mode: Optional[str] = "HTML",
    progress_cb: Optional[Callable[[int, int, int], Awaitable[None]]] = None,
) -> tuple[int, int]:
    """
    Разослать текстовое сообщение всем пользователям из базы.

    Поддерживает preformatted HTML (по умолчанию parse_mode='HTML') или
    обычный текст (parse_mode=None). Возвращает (sent, failed).
    """
    users = get_all_users()
    total = len(users)
    sent = 0
    failed = 0

    for idx, user in enumerate(users, start=1):
        user_id = user.get("user_id")
        if not user_id:
            failed += 1
            continue

        try:
            await bot.send_message(
                chat_id=user_id,
                text=text,
                parse_mode=parse_mode,
            )
            sent += 1
        except TelegramRetryAfter as e:
            wait_sec = float(getattr(e, "retry_after", 1))
            log.warning(f"FloodWait при рассылке: пауза {wait_sec}с")
            await asyncio.sleep(wait_sec + 0.5)
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=text,
                    parse_mode=parse_mode,
                )
                sent += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1

        if progress_cb and (idx % 10 == 0 or idx == total):
            try:
                await progress_cb(idx, total, sent)
            except Exception:
                pass

        if delay > 0 and idx < total:
            await asyncio.sleep(delay)

    return sent, failed


async def execute_wipe(bot: Bot, year: int):
    """
    Выполнить вайп:
    1. Сброс регистраций и лимитов пересадок
    2. Очистка завоёванных слотов и устаревших заявок
    3. Смена года и перезагрузка кэшей
    4. Открытие регистрации
    5. Обновление существующего сообщения регистрации
    6. Рассылка уведомления (username бота запрашивается один раз)
    """
    log.info(f"Выполняю вайп! Год: {year}")

    # 1. Сброс регистраций и лимитов пересадок
    requests_count = clear_requests()
    reg_count = wipe_all_registrations()
    log.info(f"Сброшено регистраций: {reg_count}")

    # 2. Очистка завоёванных слотов и висящих заявок
    conquered_count = clear_conquered_slots()
    log.info(
        f"Очищено завоёванных слотов: {conquered_count}, "
        f"открытых заявок: {requests_count}"
    )

    # 3. Меняем год и сбрасываем кэши
    set_year(year)
    reload_caches()

    # 4. Открываем регистрацию
    set_registration_open(True)

    # 5. Обновляем существующее сообщение (не создаём новое)
    from registration import update_reg_message
    await update_reg_message(bot, year)

    # 6. Один раз получаем username бота и делаем рассылку
    bot_username = ""
    try:
        me = await bot.get_me()
        bot_username = me.username or ""
    except Exception as e:
        log.warning(f"Не удалось получить username бота перед рассылкой вайпа: {e}")

    bot_line = f"\n\n{pe('🤖')} @{esc(bot_username)}" if bot_username else ""
    announcement = (
        f"{pe('✅')} <b>РЕГИСТРАЦИЯ ОТКРЫТА!</b>\n\n"
        f"{pe('⚔️')} Новый вайп — <b>{year}</b> год\n\n"
        f"Все позиции свободны!\n"
        f"Нажми кнопку ниже и займи своё место 👇"
        f"{bot_line}"
    )

    sent, failed = await broadcast_text(bot, announcement)

    mark_wipe_executed()
    log.info(
        f"Вайп выполнен! Год={year}, рег={reg_count}, "
        f"завоёв={conquered_count}, заявок={requests_count}, "
        f"уведомлено={sent}, не доставлено={failed}"
    )


async def wipe_scheduler(bot: Bot):
    """Фоновая задача — проверяет запланированный вайп каждые 30 секунд (время МСК)."""
    log.info(f"Планировщик вайпа активен (UTC+{TIMEZONE_OFFSET_HOURS})")

    while True:
        try:
            wipe_data = get_planned_wipe()

            if wipe_data and not wipe_data.get("executed"):
                planned_str = str(wipe_data.get("planned_at", "")).strip()
                year = wipe_data.get("year", get_current_year())

                try:
                    planned_dt = _parse_planned_dt(planned_str)
                except ValueError:
                    log.error(f"Неверный формат даты вайпа: {planned_str}")
                    await asyncio.sleep(60)
                    continue

                now = _now_msk()
                diff = (planned_dt - now).total_seconds()

                # За 30 минут — анонс (только один раз)
                if 0 < diff <= 1800 and not wipe_data.get("notified"):
                    log.info("Отправляю анонс вайпа (за 30 минут)")
                    time_text = _format_time_left(diff)

                    await broadcast_text(
                        bot,
                        f"{pe('⚠️')} <b>ВНИМАНИЕ! ВАЙП ЧЕРЕЗ {esc(time_text)}!</b>\n\n"
                        f"{pe('📅')} Дата открытия регистрации: <b>{esc(planned_str)} МСК</b>\n"
                        f"{pe('📅')} Год вайпа: <b>{esc(year)}</b>\n\n"
                        f"Все текущие регистрации будут сброшены.\n"
                        f"Готовься занять своё место!",
                    )
                    mark_wipe_notified()

                # Время пришло — выполняем
                if diff <= 0:
                    await execute_wipe(bot, int(year))

        except asyncio.CancelledError:
            log.info("Планировщик вайпа остановлен")
            raise
        except Exception as e:
            log.error(f"Ошибка в планировщике вайпа: {e}", exc_info=True)

        await asyncio.sleep(30)


# ===================== КОМАНДЫ =====================

@router.message(Command("wipe"), F.chat.type == ChatType.PRIVATE, F.text)
async def cmd_wipe(message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return

    args = message.text.split()[1:]

    if len(args) < 3:
        await message.answer(
            f"{pe('❌')} <b>Неверный формат!</b>\n\n"
            f"Использование:\n"
            f"<code>/wipe ДД.ММ.ГГГГ ЧЧ:ММ ГОД</code>\n\n"
            f"Примеры:\n"
            f"<code>/wipe 22.06.2026 20:00 2025</code>\n"
            f"<code>/wipe 01.07.2026 12:00 1941</code>\n\n"
            f"Время указывается по МСК (UTC+{TIMEZONE_OFFSET_HOURS}).",
            parse_mode="HTML",
        )
        return

    date_str, time_str, year_str = args[0], args[1], args[2]
    dt_str = f"{date_str} {time_str}"

    try:
        year = int(year_str)
        if not (1900 <= year <= 2100):
            raise ValueError("Год вне диапазона")
    except ValueError:
        await message.answer(
            f"{pe('❌')} Неверный год: <code>{esc(year_str)}</code>\nУкажи год от 1900 до 2100.",
            parse_mode="HTML",
        )
        return

    try:
        planned_dt = _parse_planned_dt(dt_str)
    except ValueError:
        await message.answer(
            f"{pe('❌')} Неверный формат даты: <code>{esc(dt_str)}</code>\n"
            f"Нужно: ДД.ММ.ГГГГ ЧЧ:ММ\nПример: <code>22.06.2026 20:00</code>",
            parse_mode="HTML",
        )
        return

    now = _now_msk()
    if planned_dt <= now:
        await message.answer(
            f"{pe('❌')} Дата должна быть в будущем!\n"
            f"Сейчас: <code>{now.strftime(DATE_FMT)} МСК</code>",
            parse_mode="HTML",
        )
        return

    canonical_dt_str = planned_dt.strftime(DATE_FMT)
    set_planned_wipe(canonical_dt_str, year)

    diff_sec = (planned_dt - now).total_seconds()
    time_left = _format_time_left(diff_sec)

    await message.answer(
        f"{pe('✅')} <b>Вайп запланирован!</b>\n\n"
        f"{pe('📅')} Дата открытия: <b>{esc(canonical_dt_str)} МСК</b>\n"
        f"{pe('📅')} Год вайпа: <b>{year}</b>\n"
        f"⏰ До вайпа: <b>{esc(time_left)}</b>\n\n"
        f"Что произойдёт в момент вайпа:\n"
        f"▪️ Все регистрации сбросятся\n"
        f"▪️ Все лимиты пересадок обнулятся\n"
        f"▪️ Завоёванные слоты и старые заявки очистятся\n"
        f"▪️ Год сменится на {year}\n"
        f"▪️ Регистрация откроется\n"
        f"▪️ Всем придёт уведомление\n\n"
        f"{pe('⚠️')} За 30 минут — анонс всем игрокам\n\n"
        f"Отмена: <code>/wipecancel</code>\n"
        f"Статус: <code>/wipestatus</code>",
        parse_mode="HTML",
    )

    log.info(f"Вайп запланирован: {canonical_dt_str} МСК, год={year}")


@router.message(Command("wipecancel", "wipecanel"), F.chat.type == ChatType.PRIVATE)
async def cmd_wipe_cancel(message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return

    wipe_data = get_planned_wipe()
    if not wipe_data:
        await message.answer(f"{pe('❌')} Нет активных вайпов для отмены.", parse_mode="HTML")
        return

    planned_str = wipe_data.get("planned_at", "?")
    year = wipe_data.get("year", "?")
    cancel_wipe()

    await message.answer(
        f"{pe('✅')} <b>Вайп отменён</b>\n\n"
        f"Был запланирован: <b>{esc(planned_str)} МСК</b>\n"
        f"Год: <b>{esc(year)}</b>",
        parse_mode="HTML",
    )
    log.info(f"Вайп отменён владельцем. Был: {planned_str} МСК, год: {year}")


@router.message(Command("wipestatus"), F.chat.type == ChatType.PRIVATE)
async def cmd_wipe_status(message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return

    wipe_data = get_planned_wipe()
    if not wipe_data:
        await message.answer(
            f"{pe('📋')} <b>Вайпов не запланировано</b>\n\n"
            f"Запланировать: <code>/wipe ДД.ММ.ГГГГ ЧЧ:ММ ГОД</code>",
            parse_mode="HTML",
        )
        return

    planned_str = str(wipe_data.get("planned_at", "?"))
    year = wipe_data.get("year", "?")
    notified = bool(wipe_data.get("notified", False))

    try:
        planned_dt = _parse_planned_dt(planned_str)
        now = _now_msk()
        diff_sec = (planned_dt - now).total_seconds()
        if diff_sec > 0:
            time_left = _format_time_left(diff_sec)
        else:
            time_left = "⚡ Выполняется..."
    except Exception:
        time_left = "?"

    await message.answer(
        f"{pe('📋')} <b>Статус вайпа</b>\n\n"
        f"{pe('📅')} Дата открытия: <b>{esc(planned_str)} МСК</b>\n"
        f"{pe('📅')} Год вайпа: <b>{esc(year)}</b>\n"
        f"⏰ До вайпа: <b>{esc(time_left)}</b>\n"
        f"{pe('📢')} Анонс отправлен: <b>{'✅ Да' if notified else '❌ Нет'}</b>\n\n"
        f"Отмена: <code>/wipecancel</code>",
        parse_mode="HTML",
    )


@router.message(Command("wipenow"), F.chat.type == ChatType.PRIVATE, F.text)
async def cmd_wipe_now(message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return

    args = message.text.split()[1:]

    if not args:
        await message.answer(
            f"{pe('❌')} Укажи год!\nПример: <code>/wipenow 2025</code>",
            parse_mode="HTML",
        )
        return

    try:
        year = int(args[0])
        if not (1900 <= year <= 2100):
            raise ValueError
    except ValueError:
        await message.answer(
            f"{pe('❌')} Неверный год: <code>{esc(args[0])}</code>",
            parse_mode="HTML",
        )
        return

    status_msg = await message.answer(
        f"⚡ <b>Выполняю немедленный вайп...</b>\nГод: <b>{year}</b>",
        parse_mode="HTML",
    )

    try:
        await execute_wipe(message.bot, year)
        await status_msg.edit_text(
            f"{pe('✅')} <b>Вайп выполнен!</b>\n\n"
            f"{pe('📅')} Год: <b>{year}</b>\n"
            f"▪️ Все регистрации сброшены\n"
            f"▪️ Лимиты пересадок обнулены\n"
            f"▪️ Завоёванные слоты и старые заявки очищены\n"
            f"▪️ Регистрация открыта\n"
            f"▪️ Уведомления разосланы",
            parse_mode="HTML",
        )
    except Exception as e:
        log.error(f"Ошибка немедленного вайпа: {e}", exc_info=True)
        await status_msg.edit_text(
            f"{pe('❌')} Ошибка при вайпе: <code>{esc(str(e))}</code>",
            parse_mode="HTML",
        )
