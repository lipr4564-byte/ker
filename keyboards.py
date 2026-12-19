"""
Клавиатуры (inline кнопки) для бота
"""

import uuid
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import DATA_YEARS, OWNER_ID
from data_loader import (
    get_pmcs, get_mo, get_vice, get_terror, get_other,
    get_interesting_countries, _get_available_data_years,
    find_parent_country,
)
from database import (
    get_registrations,
    get_current_year,
    get_conquered_slots,
    get_bot_status,
    is_registration_open,
    get_pending_requests,
)
from premium_emoji import btn


# ===================== ГЛАВНОЕ МЕНЮ =====================

def main_menu_kb(has_registration: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        btn("Регистрация", "reg_start", "📋", style="primary"),
        btn("Бронь сверхдержавы", "reg_superpower", "👑"),
    )
    if has_registration:
        builder.row(btn("Моя команда", "team", "🤝"), btn("Сняться", "unregister_start", "🚪", style="danger"))
    builder.row(
        btn("Мои заявки", "inbox", "📩"),
        btn("Мир", "world_menu", "🌍"),
    )
    return builder.as_markup()


# ===================== РЕГИСТРАЦИЯ — ТИП =====================

def reg_type_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("Страна", "type_country", "🏳️"))
    builder.row(btn("ЧВК", "type_pmc", "🛡️"))
    builder.row(btn("Министерство обороны / Вице-президент", "type_mo_vice", "⚔️"))
    builder.row(btn("Террористическая организация", "type_terror", "💣"))
    builder.row(btn("Иное движение (с разрешением владельца)", "type_other", "🌐"))
    builder.row(btn("Назад", "back_main", "🔙"))
    return builder.as_markup()


def mo_vice_choice_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("Министерство обороны", "type_mo", "⚔️"))
    builder.row(btn("Вице-президент/Вице-лидер", "type_vice", "🤝"))
    builder.row(btn("Назад", "back_reg_type", "🔙"))
    return builder.as_markup()


def back_to_reg_type_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("Назад", "back_reg_type", "🔙"))
    return builder.as_markup()


def cancel_to_main_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("Назад", "back_main", "🔙"))
    return builder.as_markup()


# ===================== ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ КНОПОК СЛОТОВ =====================

PAGE_SIZE = 10


def _slot_buttons(
    slots,
    storage,
    back_cb="back_reg_type",
    limit=None,
    page: int = 0,
    only_free: bool = False,
    check_parent: bool = False,
    show_controls: bool = True,
    year: int | None = None,
):
    occupied = get_registrations()
    conquered = get_conquered_slots()
    unavailable = occupied.keys() | conquered.keys()

    items = []
    for slot in slots:
        key = slot.get("key")
        if not key or key in unavailable:
            continue
        ready = True
        if check_parent:
            slot_year = year if year is not None else slot.get("year")
            parent = find_parent_country(slot, slot_year) if slot_year else None
            ready = bool(parent and parent.get("key") in occupied and parent.get("key") not in conquered)
            if only_free and not ready:
                continue
        items.append((slot, ready))

    if limit:
        items = items[:limit]

    total = len(items)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    page_items = items[start:start + PAGE_SIZE]

    builder = InlineKeyboardBuilder()
    for slot, ready in page_items:
        rid = uuid.uuid4().hex[:16]
        storage[rid] = slot["key"]
        emoji = ("✅" if ready else "⛔") if check_parent else None
        builder.row(btn(f"{slot['flag']} {slot['name']}", f"select_{rid}", emoji))

    if show_controls:
        filter_text = "Свободные: ВКЛ" if only_free else "Все доступные"
        filter_emoji = "✅" if only_free else "📋"
        if check_parent:
            builder.row(
                btn("Найти", "slot_search", "🎯"),
                btn(filter_text, "toggle_free", filter_emoji),
            )
        else:
            builder.row(btn("Найти", "slot_search", "🎯"))

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(btn("Пред.", f"slot_page_{page - 1}", "◀️"))
        nav.append(btn(f"{page + 1}/{total_pages}", "slot_noop", "📅"))
        if page < total_pages - 1:
            nav.append(btn("След.", f"slot_page_{page + 1}", "▶️"))
        builder.row(*nav)

    builder.row(btn("Назад", back_cb, "🔙"))
    return builder.as_markup()


def interesting_countries_kb(year: int, storage: dict, page: int = 0) -> InlineKeyboardMarkup:
    countries = [s for s in get_interesting_countries(year) if s["type"] == "country"]
    return _slot_buttons(countries, storage, limit=None, page=page, show_controls=True)


def pmc_kb(year: int, storage: dict, page: int = 0) -> InlineKeyboardMarkup:
    return _slot_buttons(get_pmcs(year), storage, page=page, show_controls=True)


def mo_kb(year: int, storage: dict, page: int = 0, only_free: bool = False) -> InlineKeyboardMarkup:
    return _slot_buttons(
        get_mo(year), storage, "back_mo_vice",
        page=page, only_free=only_free, check_parent=True, show_controls=True, year=year,
    )


def vice_kb(year: int, storage: dict, page: int = 0, only_free: bool = False) -> InlineKeyboardMarkup:
    return _slot_buttons(
        get_vice(year), storage, "back_mo_vice",
        page=page, only_free=only_free, check_parent=True, show_controls=True, year=year,
    )


def terror_kb(year: int, storage: dict, page: int = 0) -> InlineKeyboardMarkup:
    return _slot_buttons(get_terror(year), storage, page=page, show_controls=True)


def other_kb(year: int, storage: dict, page: int = 0) -> InlineKeyboardMarkup:
    return _slot_buttons(get_other(year), storage, page=page, show_controls=True)


def confirm_kb(action: str, confirm_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        btn("Да", f"confirm_{action}_{confirm_id}", "✅", style="success"),
        btn("Нет", "cancel_confirm", "❌", style="danger"),
    )
    return builder.as_markup()


def unregister_confirm_kb(rid: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        btn("Да, сняться", f"unregister_{rid}", "✅", style="danger"),
        btn("Нет", "back_main", "❌"),
    )
    return builder.as_markup()


# ===================== ОДОБРЕНИЕ/ОТКЛОНЕНИЕ =====================

def approve_deny_kb(request_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        btn("Разрешить", f"approve_{request_id}", "✅", style="success"),
        btn("Отказать", f"deny_{request_id}", "❌", style="danger"),
    )
    return builder.as_markup()


def pending_requests_kb(requests: dict) -> InlineKeyboardMarkup:
    """Клавиатура для просмотра и обработки активных запросов в админ-панели."""
    builder = InlineKeyboardBuilder()
    for request_id, req in requests.items():
        slot_name = str(req.get("slot_name", "?"))
        short_name = slot_name if len(slot_name) <= 22 else f"{slot_name[:21]}…"
        builder.row(
            btn(short_name, f"approve_{request_id}", "✅", style="success"),
            btn(short_name, f"deny_{request_id}", "❌", style="danger"),
        )
    builder.row(btn("В админ-панель", "back_admin", "🔙"))
    return builder.as_markup()


# ===================== АДМИН-ПАНЕЛЬ =====================

def admin_panel_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("📅 Выбрать год", "admin_year"))
    builder.row(btn("📋 Список пользователей", "admin_users"))
    builder.row(btn("📢 Рассылка", "admin_broadcast"))
    builder.row(btn("🗑️ Снять пользователя", "admin_remove"))
    builder.row(btn("👤 Ручная регистрация", "admin_manual_reg"))
    builder.row(btn("🔧 Управление пользователем", "admin_user_manage"))
    builder.row(btn("➕ Создать кастомный слот", "admin_create_slot"))

    pending_count = len(get_pending_requests(OWNER_ID))
    req_label = f"📩 Запросы ({pending_count})" if pending_count else "📩 Активные запросы"
    builder.row(btn(req_label, "admin_requests"))

    reg_open = is_registration_open()
    if reg_open:
        builder.row(btn("Закрыть регистрацию", "admin_toggle_reg", "⛔", style="danger"))
    else:
        builder.row(btn("Открыть регистрацию", "admin_toggle_reg", "✅", style="success"))

    builder.row(btn("Обновить сообщение регистрации", "admin_update_msg", "🔄"))
    builder.row(btn("Статистика", "admin_stats", "📊"))
    builder.row(
        btn("Завоёвано", "admin_conquer", "🏴"),
        btn("Снять завоёвано", "admin_unconquer", "✅", style="success"),
    )
    builder.row(btn("Снять все завоёвано", "admin_unconquer_all", "🗑️", style="danger"))
    builder.row(btn("Основные лица проекта", "admin_staff", "👥"))
    builder.row(btn("Посмотреть логи", "admin_logs", "📋"))
    builder.row(btn("Перезагрузить кэш", "admin_reload_cache", "🔄"))
    builder.row(btn("Сбросить все регистрации", "admin_wipe_regs", "⚠️", style="danger"))

    status = get_bot_status()
    if status == "on":
        builder.row(btn("Выключить бота", "admin_shutdown", "⛔", style="danger"))
    else:
        builder.row(btn("Включить бота", "admin_start_bot", "✅", style="success"))

    return builder.as_markup()


def user_manage_kb(user_id: int) -> InlineKeyboardMarkup:
    """Клавиатура управления конкретным пользователем (user_id зашит в callback_data)."""
    builder = InlineKeyboardBuilder()
    builder.row(btn("🔄 Изменить пересадки", f"manage_set_relo_{user_id}"))
    builder.row(
        btn("⛔ Забанить", f"manage_ban_{user_id}"),
        btn("✅ Разбанить", f"manage_unban_{user_id}"),
    )
    builder.row(btn("🗑️ Снять с позиции", f"manage_unreg_{user_id}"))
    builder.row(btn("🔙 В админ-панель", "back_admin"))
    return builder.as_markup()


def year_select_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    current = get_current_year()
    for year in (_get_available_data_years() or DATA_YEARS):
        label = f"✓ {year}" if year == current else str(year)
        builder.button(text=label, callback_data=f"set_year_{year}")
    builder.adjust(3)
    builder.row(btn("✏️ Свой год", "admin_custom_year"))
    builder.row(btn("🔙 Назад", "back_admin"))
    return builder.as_markup()


def back_to_admin_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(btn("🔙 В админ-панель", "back_admin"))
    return builder.as_markup()
