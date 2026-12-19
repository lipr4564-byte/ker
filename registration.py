"""
Обработчики регистрации
"""

import asyncio
import uuid
from hashlib import sha256
import database as db
from applications import Refused, active, catalog, end_contract, resolve, route, season, stamp, submit
from config import REQUEST_TTL_HOURS
from data_loader import find_parent_country
from keyboards import admin_panel_kb, cancel_to_main_kb
from premium_emoji import btn
from aiogram.utils.keyboard import InlineKeyboardBuilder
from html import escape
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ChatType

from config import OWNER_ID, MAX_RELOCATIONS, GROUP_ID, TOPIC_ID
from database import (
    get_current_year, get_user_registration,
    unregister_slot, get_user_relocations,
    get_reg_message_id, set_reg_message_id
)
from data_loader import (
    get_superpowers,
    get_data_year,
)
from keyboards import (
    reg_type_kb, mo_vice_choice_kb, interesting_countries_kb,
    pmc_kb, mo_kb, vice_kb, terror_kb, _slot_buttons,
    confirm_kb, unregister_confirm_kb, approve_deny_kb, main_menu_kb
)
from messages import build_reg_message
from logger import (
    log_registration, log_unregister, log, send_log
)
from membership import check_member
from premium_emoji import pe

router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


class RegStates(StatesGroup):
    choosing_type = State()
    choosing_slot_text = State()
    confirming_slot = State()
    waiting_other_text = State()
    waiting_superpower_text = State()
    confirming_unregister = State()
    waiting_unregister_name = State()


def esc(text: str) -> str:
    return escape(str(text))


_board_lock = asyncio.Lock()
_board_revision = 0


async def _parallel(*actions):
    """Методы Telegram в aiogram нельзя напрямую передавать в gather."""
    async def run(action):
        return await action

    return await asyncio.gather(*(run(action) for action in actions))


async def update_reg_message(bot, year: int):
    global _board_revision
    _board_revision += 1
    revision = _board_revision
    async with _board_lock:
        # Из ожидающих публикаций нужна только последняя. Данные читаются под блокировкой.
        if revision == _board_revision:
            await _publish(bot, get_current_year())


async def _publish(bot, year: int):
    """Обновить или создать сообщение регистрации в теме."""
    text = build_reg_message(year)
    msg_id = get_reg_message_id()

    if msg_id:
        try:
            await bot.edit_message_text(
                chat_id=GROUP_ID,
                message_id=msg_id,
                text=text,
                parse_mode="HTML"
            )
            return
        except Exception as e:
            err_msg = str(e)
            if "message is not modified" in err_msg:
                return
            log.warning(f"Не удалось отредактировать сообщение (id={msg_id}): {e}")
            if "message to edit not found" not in err_msg.lower():
                return
            set_reg_message_id(None)

    # Отправляем новое сообщение в тему
    try:
        sent = await bot.send_message(
            chat_id=GROUP_ID,
            message_thread_id=TOPIC_ID,
            text=text,
            parse_mode="HTML",
        )
        set_reg_message_id(sent.message_id)
        log.info(f"Новое сообщение отправлено в тему {TOPIC_ID}, id={sent.message_id}")
    except Exception as e:
        log.error(f"Критическая ошибка отправки сообщения: {e}")


def _get_user_info_from_message(user) -> tuple:
    """Извлечь username и full_name из объекта пользователя aiogram."""
    username = user.username or ""
    full_name = user.full_name or str(user.id)
    return username, full_name


# ===================== СТАРТ РЕГИСТРАЦИИ =====================

@router.callback_query(F.data == "reg_start")
async def reg_start(callback: CallbackQuery, state: FSMContext):
    user = callback.from_user

    is_member = await check_member(callback.bot, user.id)
    if not is_member:
        await callback.answer(
            "⛔ Сначала вступите в Rise of Europe!",
            show_alert=True
        )
        return
    if not db.is_registration_open():
        return await callback.answer("Регистрация закрыта.", show_alert=True)
    used = db.get_user_relocations(user.id)
    left = max(0, MAX_RELOCATIONS - used)
    await state.clear()
    await callback.message.edit_text(
        f"{pe('📋')} Выбери позицию. Текущая сохранится до подтверждения новой.\n"
        f"{pe('🔄')} Осталось бесплатных переходов: <b>{left}/{MAX_RELOCATIONS}</b>.",
        parse_mode="HTML",
        reply_markup=reg_type_kb()
    )
    await state.set_state(RegStates.choosing_type)
    await callback.answer()


def _build_slot_menu(kind: str, data_year: int, choices: dict, page: int = 0, only_free: bool = False):
    if kind == "country":
        markup = interesting_countries_kb(data_year, choices, page=page)
        text = (
            f"{pe('🏳️')} Ты решил играть за <b>Страну</b>!\n\n"
            f"Выбери интересный вариант из списка или напиши название любой страны."
        )
        if not choices:
            text += f"\n\n{pe('😔')} Все интересные варианты заняты — напиши название вручную."
    elif kind == "pmc":
        markup = pmc_kb(data_year, choices, page=page)
        text = (
            f"{pe('🛡️')} ЧВК независима. Контракт со страной можно принять позже.\n\n"
            f"Выбери из доступных вариантов или напиши название вручную."
        )
        if not choices:
            text += f"\n\n{pe('😔')} К сожалению, все ЧВК заняты."
    elif kind == "mo":
        markup = mo_kb(data_year, choices, page=page, only_free=only_free)
        text = (
            f"{pe('⚔️')} Ты решил играть за <b>Министерство обороны</b>!\n\n"
            f"{pe('✅')} — глава уже есть, можно подать заявку\n"
            f"{pe('⛔')} — сначала нужен глава страны"
        )
        if not choices:
            text += f"\n\n{pe('😔')} Подходящих свободных позиций МО сейчас нет."
    elif kind == "vice":
        markup = vice_kb(data_year, choices, page=page, only_free=only_free)
        text = (
            f"{pe('🤝')} Ты решил играть за <b>Вице-президента/Вице-лидера</b>!\n\n"
            f"{pe('✅')} — глава уже есть, можно подать заявку\n"
            f"{pe('⛔')} — сначала нужен глава страны"
        )
        if not choices:
            text += f"\n\n{pe('😔')} Подходящих свободных позиций Вице сейчас нет."
    else:
        markup = terror_kb(data_year, choices, page=page)
        text = (
            f"{pe('💣')} Ты решил играть за <b>Террористическую организацию</b>!\n\n"
            f"Выбери из списка или напиши название вручную."
        )
        if not choices:
            text += f"\n\n{pe('😔')} Все организации заняты."
    return text, markup


@router.callback_query(RegStates.choosing_type, F.data == "type_country")
async def type_country(callback: CallbackQuery, state: FSMContext):
    period = season()
    choices = {}
    text, markup = _build_slot_menu("country", get_data_year(period[0]), choices)
    await state.update_data(reg_type="country", period=period, choices=choices, page=0, only_free=False)
    await state.set_state(RegStates.choosing_slot_text)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(RegStates.choosing_type, F.data == "type_pmc")
async def type_pmc(callback: CallbackQuery, state: FSMContext):
    period = season()
    choices = {}
    text, markup = _build_slot_menu("pmc", get_data_year(period[0]), choices)
    await state.update_data(reg_type="pmc", period=period, choices=choices, page=0, only_free=False)
    await state.set_state(RegStates.choosing_slot_text)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(RegStates.choosing_type, F.data == "type_mo_vice")
async def type_mo_vice(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        f"{pe('⚔️')} Ты решил играть за <b>МО / Вице</b>!\n\nВыбери конкретную роль:",
        parse_mode="HTML",
        reply_markup=mo_vice_choice_kb()
    )
    await callback.answer()


@router.callback_query(F.data == "back_mo_vice")
async def back_mo_vice(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        f"{pe('⚔️')} Выбери конкретную роль:",
        parse_mode="HTML",
        reply_markup=mo_vice_choice_kb()
    )
    await callback.answer()


@router.callback_query(F.data == "type_mo")
async def type_mo(callback: CallbackQuery, state: FSMContext):
    period = season()
    choices = {}
    text, markup = _build_slot_menu("mo", get_data_year(period[0]), choices)
    await state.update_data(reg_type="mo", period=period, choices=choices, page=0, only_free=False)
    await state.set_state(RegStates.choosing_slot_text)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(F.data == "type_vice")
async def type_vice(callback: CallbackQuery, state: FSMContext):
    period = season()
    choices = {}
    text, markup = _build_slot_menu("vice", get_data_year(period[0]), choices)
    await state.update_data(reg_type="vice", period=period, choices=choices, page=0, only_free=False)
    await state.set_state(RegStates.choosing_slot_text)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(F.data == "type_terror")
async def type_terror(callback: CallbackQuery, state: FSMContext):
    period = season()
    choices = {}
    text, markup = _build_slot_menu("terror", get_data_year(period[0]), choices)
    await state.update_data(reg_type="terror", period=period, choices=choices, page=0, only_free=False)
    await state.set_state(RegStates.choosing_slot_text)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(F.data.startswith("slot_page_"))
async def slot_page(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    kind = data.get("reg_type")
    period = data.get("period")
    if not kind or not period or await state.get_state() != RegStates.choosing_slot_text.state:
        return await callback.answer("Выбор устарел.", show_alert=True)
    try:
        page = int(callback.data.removeprefix("slot_page_"))
    except ValueError:
        return await callback.answer()
    only_free = bool(data.get("only_free", False))
    choices = {}
    text, markup = _build_slot_menu(kind, get_data_year(period[0]), choices, page=page, only_free=only_free)
    await state.update_data(choices=choices, page=page)
    await _parallel(callback.answer(), callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=markup
    ))


@router.callback_query(F.data == "toggle_free")
async def toggle_free(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    kind = data.get("reg_type")
    period = data.get("period")
    if not kind or not period or await state.get_state() != RegStates.choosing_slot_text.state:
        return await callback.answer("Выбор устарел.", show_alert=True)
    only_free = not bool(data.get("only_free", False))
    choices = {}
    text, markup = _build_slot_menu(kind, get_data_year(period[0]), choices, page=0, only_free=only_free)
    await state.update_data(choices=choices, page=0, only_free=only_free)
    await _parallel(callback.answer("Показаны только готовые" if only_free else "Показаны все"),
                    callback.message.edit_text(text, parse_mode="HTML", reply_markup=markup))


@router.callback_query(F.data == "slot_search")
async def slot_search(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != RegStates.choosing_slot_text.state:
        return await callback.answer("Выбор устарел.", show_alert=True)
    await callback.answer()
    await callback.message.answer(
        f"{pe('🎯')} Введи название (или часть названия) для поиска в этой категории:",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "slot_noop")
async def slot_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data == "type_other")
async def type_other(callback: CallbackQuery, state: FSMContext):
    await state.update_data(reg_type="other", period=season())
    await state.set_state(RegStates.waiting_other_text)

    await callback.message.edit_text(
        f"{pe('🌐')} <b>Иное движение / формирование</b>\n\n"
        f"Напиши название формирования, за которое хочешь играть.\n\n"
        f"{pe('⚠️')} Важно: требуется разрешение владельца проекта.",
        parse_mode="HTML",
        reply_markup=None
    )
    await callback.answer()


# ===================== СВЕРХДЕРЖАВА =====================

@router.callback_query(F.data == "reg_superpower")
async def reg_superpower(callback: CallbackQuery, state: FSMContext):
    await state.update_data(reg_type="superpower", period=season())
    await state.set_state(RegStates.waiting_superpower_text)

    year = get_current_year()
    data_year = get_data_year(year)
    superpowers = get_superpowers(data_year)

    occupied = db.get_registrations()
    conquered = db.get_conquered_slots()
    sp_lines = []
    for s in superpowers:
        if s["key"] not in conquered:
            status = "🔒 Занята" if s["key"] in occupied else "✅ Свободна"
            sp_lines.append(f"{s['flag']} {esc(s['name'])} — {status}")

    sp_list = "\n".join(sp_lines) if sp_lines else "Нет доступных сверхдержав"

    await callback.message.edit_text(
        f"{pe('👑')} <b>Бронь сверхдержавы</b>\n\n"
        f"Сверхдержавы для <b>{year}</b> года:\n"
        f"{sp_list}\n\n"
        f"Напиши название сверхдержавы, которую хочешь занять.\n"
        f"{pe('⚠️')} Регистрация на сверхдержавы — только через владельца!",
        parse_mode="HTML"
    )
    await callback.answer()

def _user_link(user_id, full_name: str = "", username: str = "") -> str:
    label = str(full_name).strip() or (f"@{str(username).strip().lstrip('@')}" if username else f"ID {user_id}")
    if user_id:
        return f'<a href="tg://user?id={int(user_id)}">{esc(label)}</a>'
    return esc(label)


def describe(req):
    slot = req["slot"]
    title = "Приглашение ЧВК" if req["invite"] else "Заявка на позицию"
    link = _user_link(req["user_id"], req.get("full_name", ""), req.get("username", ""))
    body = [
        f"{pe('👤')} {link} · <code>{req['user_id']}</code>",
        f"{pe('📍')} <b>{esc(slot['flag'])} {esc(slot['name'])}</b>",
    ]
    parent = req["plan"]["parent"]
    if parent:
        body.append(f"{pe('🌍')} {esc(catalog()[parent]['name'])}")
    if req["invite"]:
        body.append(f"{pe('🛡️')} Контракт сохраняет самостоятельный слот ЧВК.")
    elif req["plan"]["move"]:
        body.append(f"{pe('🔄')} Пересадок использовано: <b>{db.get_user_relocations(req['user_id'])}/{MAX_RELOCATIONS}</b>.")
    if req["step"]:
        body.append(f"{pe('✅')} Глава страны согласен. Пересадка сверх лимита.")
    return f"{pe('📩')} <b>{title}</b> • {req['plan']['season'][0]}\n\n<blockquote>" + "\n".join(body) + "</blockquote>"


async def notify(bot, uid, text, markup=None):
    try:
        await bot.send_message(uid, text, parse_mode="HTML", reply_markup=markup)
        return True
    except Exception as exc:
        log.warning("Не удалось доставить уведомление %s: %s", uid, exc)
        return False


async def deliver(bot, rid, req):
    ok = await notify(bot, req["approver_id"], describe(req), approve_deny_kb(rid))
    if not ok:
        db.pop_request(rid)
        return "Не удалось связаться с получателем. Заявка снята, попробуй позже."
    if req["invite"]:
        return "Приглашение отправлено игроку ЧВК."
    if req["plan"]["parent"] and not req["step"]:
        return "Заявка отправлена главе страны."
    return "Заявка передана администрации."


async def announce(bot, req):
    slot = req["slot"]
    jobs = [update_reg_message(bot, get_current_year())]
    if not req["invite"]:
        jobs.append(log_registration(bot, req["user_id"], req["username"], req["full_name"],
                                     slot["name"], slot["type"]))
    await _parallel(*jobs)


async def apply_for(event, state, slot, expected, invite=False, expected_plan=None):
    user = event.from_user
    if not await check_member(event.bot, user.id):
        raise Refused("Не удалось подтвердить участие в группе.")
    if expected != season():
        raise Refused("Вайп или год изменился. Открой меню заново.")
    if expected_plan and route(user.id, slot, invite) != expected_plan:
        raise Refused("Условия изменились. Выбери позицию снова.")
    rid, req = submit(user, slot, invite)
    await state.clear()
    if rid:
        text = await deliver(event.bot, rid, req)
        if db.get_request(rid):
            text = f"{esc(slot['name'])} • {text}"
        log.info("Заявка %s → %s: %s", user.id, req["approver_id"], slot["key"])
        publish = send_log(event.bot, describe(req) + "\n" + text)
    else:
        text = f"Регистрация завершена! Твоя позиция — <b>{esc(slot['name'])}</b>."
        publish = announce(event.bot, req)
    markup = main_menu_kb(bool(get_user_registration(user.id)))
    reply = f"{pe('📋')} {text}"
    if isinstance(event, CallbackQuery):
        await _parallel(event.answer(), event.message.edit_text(reply, reply_markup=markup), publish)
    else:
        await _parallel(event.answer(reply, reply_markup=markup), publish)


async def preview(event, state, slot):
    data = await state.get_data()
    if data.get("period") != season() or slot["type"] != data.get("reg_type"):
        raise Refused("Выбор устарел. Открой меню заново.")
    uid = event.from_user.id
    plan = route(uid, slot)
    token = uuid.uuid4().hex[:16]
    await state.update_data(confirm=token, slot=slot, plan=plan)
    await state.set_state(RegStates.confirming_slot)

    used = db.get_user_relocations(uid)
    left = max(0, MAX_RELOCATIONS - used)
    regs = db.get_registrations()

    info = []
    if plan["parent"]:
        parent_slot = catalog().get(plan["parent"])
        parent_label = f"{parent_slot['flag']} {esc(parent_slot['name'])}" if parent_slot else esc(plan["parent"])
        ruler = regs.get(plan["parent"]) or {}
        ruler_contact = _user_link(ruler.get("user_id"), ruler.get("full_name", ""), ruler.get("username", ""))
        info.append(f"{pe('🌍')} Страна: {parent_label}")
        info.append(f"{pe('👑')} Одобряет глава: {ruler_contact}")
    if slot["type"] == "superpower":
        info.append(f"{pe('👑')} Сверхдержава — заявку одобряет владелец проекта.")
    elif OWNER_ID in plan["reviewers"] and (not plan["parent"] or len(plan["reviewers"]) > 1):
        info.append(f"{pe('⚠️')} Требуется разрешение администрации.")

    if plan["move"]:
        info.append(f"{pe('🔄')} Осталось бесплатных переходов: <b>{left}/{MAX_RELOCATIONS}</b>")
        if left == 0:
            info.append(f"{pe('⚠️')} Лимит исчерпан — переход согласует администрация.")
    else:
        info.append(f"{pe('🔄')} Бесплатные переходы: <b>{left}/{MAX_RELOCATIONS}</b> (первичная запись бесплатна)")

    lines = [
        f"{pe('🎯')} <b>{esc(slot['flag'])} {esc(slot['name'])}</b>",
        "",
        "<blockquote>" + "\n".join(info) + "</blockquote>",
        "",
    ]
    if plan["reviewers"]:
        lines.append(f"{pe('📩')} Отправить заявку?")
    else:
        lines.append(f"{pe('✅')} Свободна — подтвердить регистрацию?")

    text = "\n".join(lines)
    send = event.message.edit_text if isinstance(event, CallbackQuery) else event.answer
    await send(text, parse_mode="HTML", reply_markup=confirm_kb("register", token))


@router.callback_query(F.data.startswith("select_"))
async def select_slot(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    key = data.get("choices", {}).get(callback.data[7:])
    slot = catalog().get(key)
    if not slot or await state.get_state() != RegStates.choosing_slot_text.state:
        return await callback.answer("Выбор устарел.", show_alert=True)
    try:
        await preview(callback, state, slot)
    except Refused as exc:
        return await callback.answer(str(exc), show_alert=True)
    await callback.answer()


@router.message(RegStates.waiting_superpower_text, F.text, ~F.text.startswith("/"))
@router.message(RegStates.waiting_other_text, F.text, ~F.text.startswith("/"))
@router.message(RegStates.choosing_slot_text, F.text, ~F.text.startswith("/"))
async def handle_slot_text(message: Message, state: FSMContext):
    data = await state.get_data()
    kind = data["reg_type"]
    text = " ".join(message.text.split())
    if not 1 <= len(text) <= 64:
        return await message.answer("Введи название от 1 до 64 символов.")
    slots = list(catalog().values())
    options = [s for s in slots if s["type"] == kind]
    name = text.casefold()
    matches = [s for s in options if s["name"].casefold() == name]
    if not matches and kind in ("mo", "vice"):
        matches = [s for s in options if (find_parent_country(s, s["year"]) or {}).get("name", "").casefold() == name]
    if not matches:
        matches = [s for s in options if name in s["name"].casefold()]
    if not matches and kind == "other" and not any(s["name"].casefold() == name for s in slots):
        matches = [dict(key="other_custom_" + sha256(name.encode()).hexdigest()[:20],
                        name=text, type=kind, flag="🏳️", year=get_data_year(get_current_year()))]
    if not matches:
        return await message.answer(
            f"{pe('😔')} Ничего не найдено по запросу «{esc(text)}». Попробуй другое название.",
            parse_mode="HTML",
        )
    if len(matches) > 1:
        if kind in ("superpower", "other"):
            return await message.answer("Уточни название в выбранной категории или выбери кнопку.")
        choices = {}
        back_cb = "back_mo_vice" if kind in ("mo", "vice") else "back_reg_type"
        markup = _slot_buttons(
            matches, choices, back_cb=back_cb,
            limit=10, check_parent=kind in ("mo", "vice"), show_controls=False,
            year=get_data_year(data["period"][0]),
        )
        if not choices:
            return await message.answer(
                f"{pe('😔')} Все найденные позиции заняты. Попробуй другой запрос.",
                parse_mode="HTML",
            )
        await state.update_data(choices=choices)
        return await message.answer(
            f"{pe('🎯')} Найдено совпадений: <b>{len(matches)}</b>. Выбери нужную позицию:",
            parse_mode="HTML",
            reply_markup=markup,
        )
    try:
        if kind in ("superpower", "other"):
            await apply_for(message, state, matches[0], data["period"])
        else:
            await preview(message, state, matches[0])
    except Refused as exc:
        await message.answer(esc(exc), reply_markup=cancel_to_main_kb())


@router.callback_query(F.data.startswith("confirm_register_"))
async def confirm_register(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    try:
        if (await state.get_state() != RegStates.confirming_slot.state
                or data.get("confirm") != callback.data.removeprefix("confirm_register_")
                or data["plan"] != route(callback.from_user.id, data["slot"])):
            raise Refused("Выбор устарел.")
        await apply_for(callback, state, data["slot"], data["period"], expected_plan=data["plan"])
    except Refused as exc:
        await callback.answer(str(exc), show_alert=True)



@router.callback_query(F.data == "cancel_confirm")
async def cancel_confirm(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    current_reg = get_user_registration(callback.from_user.id)
    await callback.message.edit_text(
        f"{pe('❌')} Отменено. Возвращаемся в главное меню.",
        parse_mode="HTML",
        reply_markup=main_menu_kb(has_registration=bool(current_reg)),
    )
    await callback.answer()


# ===================== СНЯТИЕ С ПОЗИЦИИ =====================

@router.callback_query(F.data == "unregister_start")
async def unregister_start(callback: CallbackQuery, state: FSMContext):
    user = callback.from_user
    current_reg = get_user_registration(user.id)

    if not current_reg:
        await callback.answer("❌ Ты не зарегистрирован!", show_alert=True)
        return

    await state.set_state(RegStates.waiting_unregister_name)
    await callback.message.edit_text(
        f"{pe('🚪')} <b>Снятие с позиции</b>\n\n"
        f"{pe('📍')} Ты сейчас за: "
        f"<b>{esc(current_reg['slot_flag'])} {esc(current_reg['slot_name'])}</b>\n\n"
        f"Напиши название позиции, с которой хочешь сняться.",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(RegStates.waiting_unregister_name, F.text, ~F.text.startswith("/"))
async def handle_unregister_name(message: Message, state: FSMContext):
    user = message.from_user
    text = message.text.strip()
    current_reg = get_user_registration(user.id)

    if not current_reg:
        await message.answer(
            f"{pe('❌')} Ты не зарегистрирован.",
            parse_mode="HTML",
            reply_markup=main_menu_kb(),
        )
        await state.clear()
        return

    if text.lower() != current_reg["slot_name"].lower():
        await message.answer(
            f"{pe('❌')} Это не твоя текущая позиция.\n"
            f"{pe('📍')} Ты зарегистрирован за: <b>{esc(current_reg['slot_name'])}</b>",
            parse_mode="HTML",
        )
        return

    rid = str(uuid.uuid4())[:8]
    await state.update_data(removal=[rid, current_reg["slot_key"], stamp(current_reg)])
    await state.set_state(RegStates.confirming_unregister)

    await message.answer(
        f"{pe('⚠️')} Ты уверен, что хочешь сняться с "
        f"<b>{esc(current_reg['slot_name'])}</b>?",
        parse_mode="HTML",
        reply_markup=unregister_confirm_kb(rid),
    )


@router.callback_query(F.data.startswith("unregister_"))
async def unregister(callback: CallbackQuery, state: FSMContext):
    if callback.data == "unregister_start":
        return

    rid = callback.data[len("unregister_"):]
    current = get_user_registration(callback.from_user.id)
    data = await state.get_data()
    slot_key = current and current["slot_key"]
    if data.get("removal") != [rid, slot_key, stamp(current)]:
        return await callback.answer("Снятие устарело.", show_alert=True)

    if not slot_key:
        await callback.answer("❌ Данные устарели.", show_alert=True)
        return

    user = callback.from_user
    bot = callback.bot
    year = get_current_year()
    username, full_name = _get_user_info_from_message(user)

    removed = unregister_slot(slot_key)

    if removed:
        await _parallel(
            log_unregister(bot, user.id, username, full_name, removed.get("slot_name", "?")),
            update_reg_message(bot, year),
            callback.message.edit_text(
                f"{pe('✅')} Ты успешно снялся с позиции "
                f"<b>{esc(removed.get('slot_name', '?'))}</b>.",
                parse_mode="HTML",
                reply_markup=main_menu_kb(has_registration=False),
            ),
        )
    else:
        await callback.message.edit_text(
            f"{pe('❌')} Не удалось снять с позиции. Возможно, ты уже снялся.",
            parse_mode="HTML",
            reply_markup=main_menu_kb(has_registration=False),
        )

    await state.clear()
    await callback.answer()

@router.callback_query(F.data == "back_reg_type")
async def back_reg_type(callback: CallbackQuery, state: FSMContext):
    await state.set_state(RegStates.choosing_type)
    await callback.message.edit_text(
        f"{pe('📋')} Выбери из списка ниже, за кого ты хочешь зарегистрироваться:",
        parse_mode="HTML",
        reply_markup=reg_type_kb()
    )
    await callback.answer()


@router.callback_query(F.data.startswith(("approve_", "deny_", "cancelreq_")))
async def decide(callback: CallbackQuery):
    action, rid = callback.data.split("_", 1)
    actor = callback.from_user.id
    action = "cancel" if action == "cancelreq" else action
    try:
        req = active(rid=rid).get(rid)
        if not req or actor != req["user_id" if action == "cancel" else "approver_id"]:
            raise Refused("Заявка устарела или предназначена другому игроку.")
        if action == "approve":
            participants = {req["user_id"]}
            if req["plan"]["ruler"]:
                participants.add(req["plan"]["ruler"][0])
            if req["invite"]:
                participants.add(actor)
            members = await _parallel(*(check_member(callback.bot, uid) for uid in participants))
            if not all(members):
                raise Refused("Не удалось проверить участие в группе. Попробуй позже.")
        title = describe(req)
        next_id, req = resolve(rid, actor, action)
    except Refused as exc:
        return await callback.answer(str(exc), show_alert=True)
    status = {"approve": "Одобрено", "deny": "Отклонено", "cancel": "Заявка отозвана"}[action]
    if next_id:
        status = await deliver(callback.bot, next_id, req)
    recipient = req["approver_id"] if action == "cancel" else req["user_id"]
    jobs = [
        notify(callback.bot, recipient, f"{title}\n\n<b>{status}</b>",
               main_menu_kb(bool(get_user_registration(recipient)))),
        send_log(callback.bot, title + f"\n{status} · ID {actor}"),
        callback.answer(),
    ]
    if action == "approve" and not next_id:
        jobs.append(announce(callback.bot, req))
    sent, *_ = await _parallel(*jobs)
    if not sent:
        status += " • Уведомление не доставлено"
    await callback.message.edit_text(f"{title}\n\n<b>{status}</b>", reply_markup=cancel_to_main_kb())


@router.callback_query(F.data == "admin_toggle_reg")
async def toggle(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return await callback.answer("Нет доступа.")
    db.set_registration_open(not db.is_registration_open())
    await callback.message.edit_reply_markup(reply_markup=admin_panel_kb())
    await callback.answer("Регистрация открыта" if db.is_registration_open() else "Регистрация закрыта")


@router.callback_query(F.data.in_({"inbox", "admin_requests"}) | F.data.startswith("inboxpage_"))
async def inbox(callback: CallbackQuery):
    uid = callback.from_user.id
    if callback.data == "admin_requests" and uid != OWNER_ID:
        return await callback.answer("Нет доступа.")
    requests = list(active(viewer=uid).items())
    page = int(callback.data[10:]) if callback.data[10:].isdigit() else 0
    page = min(page, max(0, (len(requests)-1)//8))
    kb = InlineKeyboardBuilder()
    for rid, req in requests[8*page:8*page+8]:
        prefix = "Входящая" if uid == req["approver_id"] else "Моя"
        kb.row(btn(f"{prefix} · {req['slot_name'][:32]} · {req['full_name'][:14]}", "card_" + rid, "📩"))
    if page:
        kb.row(btn("Предыдущие", f"inboxpage_{page-1}"))
    if len(requests) > (page+1)*8:
        kb.row(btn("Следующие", f"inboxpage_{page+1}"))
    if uid == OWNER_ID:
        kb.row(btn("Админ-панель", "back_admin", "🔧"))
    kb.row(btn("В меню", "back_main", "🏠"))
    await callback.message.edit_text(f"{pe('📩')} <b>Мои заявки • {len(requests)}</b>\n"
                                     f"Срок рассмотрения — {REQUEST_TTL_HOURS} ч.", reply_markup=kb.as_markup())
    await callback.answer()


@router.callback_query(F.data.startswith("card_"))
async def card(callback: CallbackQuery):
    rid = callback.data[5:]
    req = active(rid=rid).get(rid)
    uid = callback.from_user.id
    if not req or uid not in (req["user_id"], req["approver_id"]):
        return await callback.answer("Заявка недоступна.")
    kb = InlineKeyboardBuilder()
    if uid == req["approver_id"]:
        kb.attach(InlineKeyboardBuilder.from_markup(approve_deny_kb(rid)))
    if uid == req["user_id"]:
        kb.row(btn("Отозвать", "cancelreq_" + rid, "❌"))
    kb.row(btn("К заявкам", "inbox", "🔙"))
    await callback.message.edit_text(describe(req), reply_markup=kb.as_markup())
    await callback.answer()


@router.callback_query(F.data == "team")
async def team(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    current = get_user_registration(uid)
    if not current:
        return await callback.answer("Сначала выбери позицию.")
    await state.clear()
    regs, slots = db.get_registrations(), catalog()
    key = current["slot_key"]
    kb = InlineKeyboardBuilder()
    choices = {}
    text = f"{pe('🤝')} <b>{esc(current['slot_name'])}</b>\n"
    team_lines = [f"{pe('🔄')} Самостоятельные пересадки: <b>{db.get_user_relocations(uid)}/{MAX_RELOCATIONS}</b>"]
    if key in slots and current["slot_type"] in ("country", "superpower"):
        for role, player in regs.items():
            if role in slots and player["slot_type"] in ("mo", "vice"):
                if (find_parent_country(slots[role], slots[role]["year"]) or {}).get("key") == key:
                    p_link = _user_link(player.get("user_id"), player.get("full_name", ""), player.get("username", ""))
                    team_lines.append(f"{pe('👤')} {esc(player['slot_name'])} — {p_link}")
        contract = next((k for k, r in regs.items() if r.get("contract") == key), None)
        text += f"\n<blockquote>" + "\n".join(team_lines) + "</blockquote>"
        if not contract:
            text += "\n\nМожно пригласить одну зарегистрированную независимую ЧВК."
            conquered = db.get_conquered_slots()
            for k, r in regs.items():
                if k in slots and r["slot_type"] == "pmc" and not r.get("contract") and k not in conquered:
                    token = uuid.uuid4().hex[:16]
                    choices[token] = [k, stamp(r)]
                    kb.row(btn("Пригласить • " + r["slot_name"], "invite_" + token, "🛡️"))
    else:
        contract = key if current.get("contract") else None
        text += f"\n<blockquote>" + "\n".join(team_lines) + "</blockquote>"
        if current["slot_type"] == "pmc" and not contract:
            text += "\n\nНезависимая ЧВК. Приглашения появятся в заявках."
    if contract:
        pmc = regs[contract]
        country = regs[pmc["contract"]]
        text += f"\nКонтракт — {esc(pmc['slot_name'])} → {esc(country['slot_name'])}"
        token = uuid.uuid4().hex[:16]
        await state.update_data(end_token=token, contract=contract,
                                parties=[stamp(pmc), stamp(country), pmc["contract"], pmc.get("contract_id")])
        kb.row(btn("Расторгнуть контракт", "release_" + token, "🚪"))
    await state.update_data(invites=choices, source=stamp(current), period=season())
    kb.row(btn("В меню", "back_main", "🏠"))
    await callback.message.edit_text(text, reply_markup=kb.as_markup())
    await callback.answer()


@router.callback_query(F.data.startswith(("invite_", "release_")))
async def contract_action(callback: CallbackQuery, state: FSMContext):
    action, token = callback.data.split("_", 1)
    data = await state.get_data()
    uid = callback.from_user.id
    try:
        if action == "release" and token == data.get("end_token"):
            other = end_contract(uid, data["contract"], data["parties"])
            await state.clear()
            await notify(callback.bot, other, "Контракт расторгнут. ЧВК снова независима.")
            await update_reg_message(callback.bot, get_current_year())
            await callback.message.edit_text("Контракт расторгнут.", reply_markup=cancel_to_main_kb())
            return await callback.answer()
        if action == "invite" and token in data.get("invites", {}):
            key, target = data["invites"][token]
            slot = catalog().get(key)
            if slot:
                plan = route(uid, slot, True)
                if plan["source"] == data["source"] and plan["target"] == target:
                    return await apply_for(callback, state, slot, data["period"], True, plan)
        raise Refused("Состав изменился. Открой команду заново.")
    except Refused as exc:
        await callback.answer(str(exc), show_alert=True)

