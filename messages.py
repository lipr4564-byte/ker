"""
Формирование сообщений бота
"""

from html import escape
from typing import List

from config import BOT_USERNAME
from data_loader import (
    get_all_countries, get_mo, get_vice, get_pmcs,
    get_terror, get_other, get_superpowers, get_data_year,
)
from database import get_registrations, get_current_year, get_user_data, get_conquered_slots, get_staff
from premium_emoji import ce, pe

MAX_REG_MESSAGE_LEN = 4000


def format_user_mention(reg: dict) -> str:
    """
    Форматировать кликабельную ссылку на пользователя (tg://user?id=...).
    Если user_id отсутствует — откатывается на @username или имя.
    """
    username = reg.get("username")
    full_name = reg.get("full_name")
    user_id = reg.get("user_id")

    label = ""
    if full_name and str(full_name).strip():
        label = escape(str(full_name).strip())
    elif username and str(username).strip():
        label = "@" + escape(str(username).strip().lstrip("@"))
    elif user_id:
        user_data = get_user_data(user_id)
        if user_data:
            fname = user_data.get("full_name")
            uname = user_data.get("username")
            if fname and str(fname).strip():
                label = escape(str(fname).strip())
            elif uname and str(uname).strip():
                label = "@" + escape(str(uname).strip().lstrip("@"))

    if user_id:
        return f'<a href="tg://user?id={int(user_id)}">{label or f"Пользователь #{user_id}"}</a>'
    return label or "#?"


def _collect_section_lines(slots: List[dict], regs: dict) -> List[str]:
    lines: List[str] = []
    for slot in slots:
        key = slot.get("key", "")
        if not key:
            continue
        reg = regs.get(key)
        if reg:
            mention = format_user_mention(reg)
            flag = escape(str(slot.get("flag", "🏳️")))
            name = escape(str(slot.get("name", "?")))
            country = regs.get(reg.get("contract"))
            if country:
                name += " → " + escape(country["slot_name"])
            lines.append(f"{flag} {name} — {mention}")
    return lines


def _format_section_lines(lines: List[str], hidden: int = 0) -> str:
    if not lines and hidden <= 0:
        return "Свободны"
    parts = list(lines)
    if hidden > 0:
        parts.append(f"… и ещё {hidden}")
    return "\n".join(parts)


def _blockquote(content: str, expandable: bool = False) -> str:
    tag = "blockquote expandable" if expandable else "blockquote"
    return f"<{tag}>{content}</blockquote>"


def _is_long(text: str, threshold: int = 6) -> bool:
    return text.count("\n") >= threshold


def _assemble_reg_message(
    display_year: int,
    countries_text: str,
    mo_vice_text: str,
    pmc_text: str,
    terror_text: str,
    staff_text: str,
) -> str:
    return (
        f"{ce('5291778653636551643', '🌍')} "
        f"<b>Привет! Добро пожаловать в Rise of Europe!</b>\n\n"
        f"ДЛЯ РЕГИСТРАЦИИ напиши боту — @{escape(str(BOT_USERNAME).lstrip('@'))}\n\n"
        f"{ce('5291920885773526040', '📅')} "
        f"<b>Текущий вайп:</b> {display_year} год\n\n"
        f"─────────────────────\n"
        f"{ce('5291925893705398356', '🏳️')} <b>Занятые страны (включая сверхдержавы):</b>\n"
        f"{_blockquote(countries_text, _is_long(countries_text))}\n\n"
        f"{ce('5292251447931461936', '⚔️')} <b>Занятые МО/Вице стран:</b>\n"
        f"{_blockquote(mo_vice_text, _is_long(mo_vice_text))}\n\n"
        f"{ce('5289736924968283535', '🛡️')} <b>Занятые ЧВК:</b>\n"
        f"{_blockquote(pmc_text, _is_long(pmc_text))}\n\n"
        f"{ce('5292251447931461936', '💣')} "
        f"<b>Занятые террористические организации / движения / партии:</b>\n"
        f"{_blockquote(terror_text, _is_long(terror_text))}\n\n"
        f"─────────────────────\n"
        f"{ce('5291926718339114379', '👥')} <b>Основные лица проекта:</b>\n"
        f"{_blockquote(staff_text)}"
    )


def build_reg_message(display_year: int = None) -> str:
    if display_year is None:
        display_year = get_current_year()

    data_year = get_data_year(display_year)
    regs = get_registrations()

    countries = get_all_countries(data_year)
    superpowers = get_superpowers(data_year)
    all_countries = countries + superpowers
    mo_vice = get_mo(data_year) + get_vice(data_year)
    pmcs = get_pmcs(data_year)
    terror_list = get_terror(data_year)
    other_list = get_other(data_year)
    terror_other_predefined = terror_list + other_list

    sections = [
        _collect_section_lines(all_countries, regs),
        _collect_section_lines(mo_vice, regs),
        _collect_section_lines(pmcs, regs),
        _collect_section_lines(terror_other_predefined, regs),
    ]

    # Добавляем кастомные иные движения, не попавшие в предустановленные списки
    predefined_other_keys = {s["key"] for s in other_list if s.get("key")}
    custom_others = {
        k: v for k, v in regs.items()
        if v.get("slot_type") == "other" and k not in predefined_other_keys
    }
    if custom_others:
        for reg in custom_others.values():
            mention = format_user_mention(reg)
            flag = escape(str(reg.get("slot_flag", "🏳️")))
            name = escape(str(reg.get("slot_name", "?")))
            sections[3].append(f"{flag} {name} — {mention}")

    staff_lines = [
        f"{escape(str(role))} — {escape(str(uname))}"
        for role, uname in get_staff().items()
    ]
    staff_text = "\n".join(staff_lines)

    hidden_counts = [0, 0, 0, 0]

    def _render() -> str:
        return _assemble_reg_message(
            display_year,
            _format_section_lines(sections[0], hidden_counts[0]),
            _format_section_lines(sections[1], hidden_counts[1]),
            _format_section_lines(sections[2], hidden_counts[2]),
            _format_section_lines(sections[3], hidden_counts[3]),
            staff_text,
        )

    msg = _render()

    # Защита от лимита Telegram (4096 символов): аккуратно усекаем самую длинную секцию
    while len(msg) > MAX_REG_MESSAGE_LEN:
        longest_idx = max(range(len(sections)), key=lambda i: len(sections[i]))
        if not sections[longest_idx]:
            break
        sections[longest_idx].pop()
        hidden_counts[longest_idx] += 1
        msg = _render()

    return msg


def build_world_message(display_year: int = None) -> str:
    """Компактная карточка мира для игроков (/world и кнопка «Мир»)."""
    if display_year is None:
        display_year = get_current_year()
    data_year = get_data_year(display_year)
    regs = get_registrations()
    conquered = get_conquered_slots()

    superpowers = get_superpowers(data_year)
    countries = get_all_countries(data_year)
    mo_list = get_mo(data_year)
    vice_list = get_vice(data_year)
    pmcs = get_pmcs(data_year)
    terror = get_terror(data_year)

    def _stats(slots):
        total = len(slots)
        taken = sum(1 for s in slots if s.get("key") in regs)
        lost = sum(1 for s in slots if s.get("key") in conquered)
        free = max(0, total - taken - lost)
        return taken, free, lost

    sp_t, sp_f, _ = _stats(superpowers)
    c_t, c_f, c_l = _stats(countries)
    mv_t, mv_f, _ = _stats(mo_list + vice_list)
    p_t, p_f, _ = _stats(pmcs)
    t_t, t_f, _ = _stats(terror)

    stats_block = "\n".join([
        f"{pe('👑')} Сверхдержавы: <b>{sp_t}</b> занято · <b>{sp_f}</b> своб.",
        f"{pe('🏳️')} Страны: <b>{c_t}</b> занято · <b>{c_f}</b> своб." + (f" · <b>{c_l}</b> завоёв." if c_l else ""),
        f"{pe('⚔️')} МО и Вице: <b>{mv_t}</b> занято · <b>{mv_f}</b> своб.",
        f"{pe('🛡️')} ЧВК: <b>{p_t}</b> занято · <b>{p_f}</b> своб.",
        f"{pe('💣')} Орг.: <b>{t_t}</b> занято · <b>{t_f}</b> своб.",
    ])

    sp_lines = []
    for s in superpowers:
        k = s.get("key", "")
        if k in conquered:
            status = "завоёвана"
        elif k in regs:
            status = format_user_mention(regs[k])
        else:
            status = "свободна"
        sp_lines.append(f"{escape(str(s.get('flag', '🏳️')))} {escape(str(s.get('name', '?')))} — {status}")

    country_lines = _collect_section_lines(countries, regs)
    country_text = _format_section_lines(country_lines)

    msg = (
        f"{pe('🌍')} <b>Мир Rise of Europe • {display_year}</b>\n\n"
        f"{_blockquote(stats_block)}\n\n"
        f"{pe('👑')} <b>Сверхдержавы:</b>\n"
        f"{_blockquote(chr(10).join(sp_lines), _is_long(chr(10).join(sp_lines), 8))}\n\n"
        f"{pe('🏳️')} <b>Занятые страны:</b>\n"
        f"{_blockquote(country_text, _is_long(country_text))}"
    )

    hidden = 0
    while len(msg) > MAX_REG_MESSAGE_LEN and country_lines:
        country_lines.pop()
        hidden += 1
        country_text = _format_section_lines(country_lines, hidden=hidden)
        msg = (
            f"{pe('🌍')} <b>Мир Rise of Europe • {display_year}</b>\n\n"
            f"{_blockquote(stats_block)}\n\n"
            f"{pe('👑')} <b>Сверхдержавы:</b>\n"
            f"{_blockquote(chr(10).join(sp_lines), _is_long(chr(10).join(sp_lines), 8))}\n\n"
            f"{pe('🏳️')} <b>Занятые страны:</b>\n"
            f"{_blockquote(country_text, _is_long(country_text))}"
        )
    return msg


TYPE_NAMES = {
    "country": "страну",
    "superpower": "сверхдержаву",
    "pmc": "ЧВК",
    "mo": "Министерство обороны",
    "vice": "Вице-президента/Вице-лидера",
    "terror": "Террористическую организацию",
    "other": "Иное движение/формирование",
}

TYPE_NAMES_ACCUSATIVE = {
    "country": "Страну",
    "superpower": "Сверхдержаву",
    "pmc": "ЧВК",
    "mo": "Министерство обороны",
    "vice": "Вице-президента/Вице-лидера",
    "terror": "Террористическую организацию",
    "other": "Иное движение/формирование",
}
