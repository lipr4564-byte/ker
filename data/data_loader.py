"""
Загрузчик данных из countries.txt, interesting.txt, year_map.txt
"""

import os
import re
from typing import List, Dict, Optional
from config import DATA_FILE, INTERESTING_FILE, YEAR_MAP_FILE, DEFAULT_YEAR
from logger import log

# ===================== КЭШИ =====================

_slots_cache: Dict[int, List[dict]] = {}                 # год -> список слотов
_year_map_cache: Optional[Dict[int, int]] = None         # отображаемый год -> год данных
_interesting_cache: Optional[Dict[int, List[str]]] = None  # год -> список названий
_all_keys_cache: Dict[str, dict] = {}                    # ключ -> слот (для быстрого поиска)
_available_years_cache: Optional[List[int]] = None       # доступные годы в countries.txt

# Слова, которые не несут уникального смысла названия страны
_STOP_WORDS = {
    "мо", "вице", "президент", "канцлер", "министр", "чвк", "армия",
    "легион", "полк", "корпус", "республика", "республики", "народная",
    "область", "и", "в", "на", "по", "о", "с", "к", "от",
}


# ===================== ПАРСИНГ YEAR_MAP =====================

def _load_year_map() -> Dict[int, int]:
    """
    Загрузить маппинг годов из year_map.txt
    Формат: 1937=1936
    """
    result = {}
    if not os.path.exists(YEAR_MAP_FILE):
        log.warning(f"year_map.txt не найден: {YEAR_MAP_FILE}")
        return result

    with open(YEAR_MAP_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                parts = line.split("=", 1)
                try:
                    display = int(parts[0].strip())
                    data = int(parts[1].strip())
                    result[display] = data
                except ValueError:
                    continue
    return result


def get_data_year(display_year: int) -> int:
    """
    Получить год данных для отображаемого года.
    Если нет в маппинге — возвращает сам год если есть данные,
    иначе ближайший меньший.
    """
    global _year_map_cache

    if _year_map_cache is None:
        _year_map_cache = _load_year_map()

    # Прямое попадание в маппинг
    if display_year in _year_map_cache:
        return _year_map_cache[display_year]

    # Загружаем доступные годы данных
    available = _get_available_data_years()

    # Если год сам по себе есть в данных
    if display_year in available:
        return display_year

    # Ищем ближайший меньший
    smaller = [y for y in available if y <= display_year]
    if smaller:
        return max(smaller)

    # Ближайший больший
    bigger = [y for y in available if y > display_year]
    if bigger:
        return min(bigger)

    return DEFAULT_YEAR


def _get_available_data_years() -> List[int]:
    """Получить список годов, которые реально есть в countries.txt"""
    global _available_years_cache
    if _available_years_cache is not None:
        return _available_years_cache

    years = set()
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("|")
                if len(parts) >= 1:
                    try:
                        years.add(int(parts[0].strip()))
                    except ValueError:
                        continue
    _available_years_cache = sorted(years)
    return _available_years_cache


# ===================== ПАРСИНГ COUNTRIES.TXT =====================

def _make_key(year: int, slot_type: str, flag: str, name: str) -> str:
    """
    Генерация уникального ключа слота.
    Формат: {year}_{type}_{очищенное_название}
    Параметр flag сохранён для обратной совместимости сигнатуры и в ключе не используется.
    """
    del flag
    clean_name = re.sub(r"[^\w\s]", "", name, flags=re.UNICODE)
    clean_name = clean_name.strip().replace(" ", "_").lower()
    return f"{year}_{slot_type}_{clean_name}"


def _load_slots_for_year(year: int) -> List[dict]:
    """
    Загрузить все слоты для конкретного года из countries.txt
    Формат строки: ГОД|ТИП|ФЛАГ|НАЗВАНИЕ|СВЕРХДЕРЖАВА
    """
    if not os.path.exists(DATA_FILE):
        log.error(f"Файл данных не найден: {DATA_FILE}")
        return []

    slots = []
    with open(DATA_FILE, encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue

            parts = line.split("|")
            if len(parts) < 4:
                log.warning(f"Строка {line_num}: недостаточно полей: {line}")
                continue

            try:
                line_year = int(parts[0].strip())
            except ValueError:
                log.warning(f"Строка {line_num}: неверный год: {parts[0]}")
                continue

            if line_year != year:
                continue

            slot_type = parts[1].strip().lower()
            flag = parts[2].strip()
            name = parts[3].strip()
            is_superpower_str = parts[4].strip().lower() if len(parts) > 4 else "нет"
            is_superpower = is_superpower_str in ("да", "yes", "true", "1")

            key = _make_key(year, slot_type, flag, name)

            slot = {
                "key": key,
                "type": slot_type,
                "flag": flag,
                "name": name,
                "year": year,
                "superpower": is_superpower,
            }
            slots.append(slot)

    log.info(f"Загружено {len(slots)} слотов для {year} года")
    return slots


def _ensure_loaded(year: int):
    """Убедиться что слоты для года загружены в кэш."""
    if year not in _slots_cache:
        slots = _load_slots_for_year(year)
        _slots_cache[year] = slots
        for slot in slots:
            _all_keys_cache[slot["key"]] = slot


def reload_caches():
    """Сбросить все кэши (вызывается при смене года)."""
    global _year_map_cache, _interesting_cache, _available_years_cache
    _slots_cache.clear()
    _year_map_cache = None
    _interesting_cache = None
    _all_keys_cache.clear()
    _available_years_cache = None
    log.info("Кэши data_loader сброшены")


# ===================== ПОЛУЧЕНИЕ СЛОТОВ =====================

def get_slots_for_year(year: int) -> List[dict]:
    """Получить все слоты для года."""
    _ensure_loaded(year)
    return _slots_cache.get(year, [])


def get_slots_by_type(slot_type: str, year: int) -> List[dict]:
    """Получить слоты заданного типа для указанного года."""
    target = slot_type.strip().lower()
    slots = get_slots_for_year(year)
    return [s for s in slots if s["type"] == target]


def get_all_countries(year: int) -> List[dict]:
    """Страны (country) — без сверхдержав."""
    return get_slots_by_type("country", year)


def get_regular_countries(year: int) -> List[dict]:
    """Обычные страны (не сверхдержавы)."""
    return get_all_countries(year)


def get_superpowers(year: int) -> List[dict]:
    """Сверхдержавы."""
    return get_slots_by_type("superpower", year)


def get_pmcs(year: int) -> List[dict]:
    """ЧВК."""
    return get_slots_by_type("pmc", year)


def get_mo(year: int) -> List[dict]:
    """Министерства обороны."""
    return get_slots_by_type("mo", year)


def get_vice(year: int) -> List[dict]:
    """Вице-президенты/лидеры."""
    return get_slots_by_type("vice", year)


def get_terror(year: int) -> List[dict]:
    """Террористические организации."""
    return get_slots_by_type("terror", year)


def get_other(year: int) -> List[dict]:
    """Иные движения."""
    return get_slots_by_type("other", year)


# ===================== РОДИТЕЛЬСКАЯ СТРАНА =====================

def _tokenize(text: str, strip_parens: bool = False) -> List[str]:
    if strip_parens:
        text = re.sub(r"\([^)]*\)", " ", text)
    words = re.findall(r"\w+", text.lower().replace("ё", "е"), flags=re.UNICODE)
    return [w for w in words if w and w not in _STOP_WORDS]


def _lcp_len(a: str, b: str) -> int:
    limit = min(len(a), len(b))
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def _word_match_score(sub_word: str, parent_word: str) -> int:
    if sub_word == parent_word:
        return 3
    min_len = min(len(sub_word), len(parent_word))
    if min_len >= 4:
        lcp = _lcp_len(sub_word, parent_word)
        if lcp >= 4 and lcp >= min_len - 2:
            return 2
    return 0


def _name_match_score(sub_name: str, parent_name: str) -> int:
    """Вычислить оценку совпадения названия подчинённого слота с названием страны."""
    sub_base = _tokenize(sub_name, strip_parens=True)
    parent_base = _tokenize(parent_name, strip_parens=True)
    if not sub_base or not parent_base:
        # fallback на полные названия если всё было в скобках/стоп-словах
        sub_base = [w for w in re.findall(r"\w+", sub_name.lower().replace("ё", "е")) if w]
        parent_base = [w for w in re.findall(r"\w+", parent_name.lower().replace("ё", "е")) if w]

    score = 0
    matched_parent_words = set()
    for sw in sub_base:
        best_for_sw = 0
        best_pw = None
        for pw in parent_base:
            s = _word_match_score(sw, pw)
            if s > best_for_sw:
                best_for_sw = s
                best_pw = pw
        if best_for_sw > 0 and best_pw is not None:
            score += best_for_sw
            matched_parent_words.add(best_pw)

    # Учитываем также полные названия с учётом слов вроде "республика" для уточнения
    # ("МО Китайской Республики" vs "Китайская Республика (Гоминьдан)" vs "Коммунистический Китай (КПК)")
    sub_full = set(re.findall(r"\w+", re.sub(r"\([^)]*\)", " ", sub_name.lower().replace("ё", "е"))))
    parent_full = set(re.findall(r"\w+", re.sub(r"\([^)]*\)", " ", parent_name.lower().replace("ё", "е"))))
    for sw in sub_full:
        if sw in _STOP_WORDS and len(sw) >= 5:
            for pw in parent_full:
                if _word_match_score(sw, pw) > 0:
                    score += 2
                    break

    return score


def find_parent_country(slot: dict, year: int) -> Optional[dict]:
    """
    Найти родительскую страну/сверхдержаву в том же году данных
    для слотов типов 'mo', 'vice', 'pmc'.
    Возвращает словарь слота родителя или None (если родителя нет — например, независимая ЧВК).
    """
    if not isinstance(slot, dict):
        return None
    slot_type = str(slot.get("type", "")).strip().lower()
    if slot_type not in ("mo", "vice", "pmc"):
        return None

    flag = str(slot.get("flag", "")).strip()
    sub_name = str(slot.get("name", "")).strip()

    all_slots = get_slots_for_year(year)
    parents = [s for s in all_slots if s["type"] in ("superpower", "country")]
    if not parents:
        return None

    same_flag = [s for s in parents if s["flag"] == flag] if flag else []

    if len(same_flag) == 1:
        return same_flag[0]

    if len(same_flag) > 1:
        # Оцениваем совпадение по названию среди стран с тем же флагом
        ranked = []
        for idx, cand in enumerate(same_flag):
            score = _name_match_score(sub_name, cand["name"])
            is_sp = 1 if cand["type"] == "superpower" else 0
            # Сортируем: макс. совпадение по названию, затем сверхдержава, затем порядок в файле
            ranked.append((score, is_sp, -idx, cand))
        ranked.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return ranked[0][3]

    # Если стран с таким флагом нет:
    # - для ЧВК (международные/вымышленные/отсутствующей страны) возвращаем None
    # - для МО/Вице пробуем строгий поиск по названию среди всех стран года
    if slot_type in ("mo", "vice"):
        ranked = []
        for idx, cand in enumerate(parents):
            score = _name_match_score(sub_name, cand["name"])
            if score >= 2:
                is_sp = 1 if cand["type"] == "superpower" else 0
                ranked.append((score, is_sp, -idx, cand))
        if ranked:
            ranked.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
            if len(ranked) == 1 or ranked[0][0] > ranked[1][0]:
                return ranked[0][3]

    return None


# ===================== ИНТЕРЕСНЫЕ СТРАНЫ =====================

def _load_interesting() -> Dict[int, List[str]]:
    """
    Загрузить интересные страны из interesting.txt
    Формат: ГОД|Страна1|Страна2|...
    """
    result = {}
    if not os.path.exists(INTERESTING_FILE):
        log.warning(f"interesting.txt не найден: {INTERESTING_FILE}")
        return result

    with open(INTERESTING_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")
            if len(parts) < 2:
                continue
            try:
                year = int(parts[0].strip())
                names = [p.strip() for p in parts[1:] if p.strip()]
                result[year] = names
            except ValueError:
                continue

    return result


def get_interesting_countries(year: int) -> List[dict]:
    """
    Получить список интересных стран для года.
    Возвращает список слот-словарей (как у обычных слотов).
    """
    global _interesting_cache

    if _interesting_cache is None:
        _interesting_cache = _load_interesting()

    interesting_names = _interesting_cache.get(year, [])
    if not interesting_names:
        log.warning(f"Нет интересных стран для года {year} в interesting.txt")
        return get_all_countries(year)[:10]

    all_slots = get_slots_for_year(year)

    result = []
    for name in interesting_names:
        slot = next(
            (s for s in all_slots if s["name"].lower() == name.lower()),
            None,
        )
        if slot:
            result.append(slot)
        else:
            log.warning(f"Интересная страна '{name}' не найдена в слотах {year} года")

    return result


# ===================== ПОИСК СЛОТОВ =====================

def find_slot_by_key(key: str) -> Optional[dict]:
    """
    Найти слот по ключу.
    Ищет во всех загруженных годах.
    """
    if key in _all_keys_cache:
        return _all_keys_cache[key]

    for year in _get_available_data_years():
        _ensure_loaded(year)
        if key in _all_keys_cache:
            return _all_keys_cache[key]

    return None


def find_slot_by_name(name: str, year: int) -> Optional[dict]:
    """
    Найти слот по точному или частичному названию в конкретном году.
    """
    _ensure_loaded(year)
    slots = _slots_cache.get(year, [])
    name_lower = name.strip().lower()

    # Точное совпадение
    slot = next((s for s in slots if s["name"].lower() == name_lower), None)
    if slot:
        return slot

    # Частичное совпадение
    slot = next((s for s in slots if name_lower in s["name"].lower()), None)
    return slot


def find_slot_by_name_all_years(name: str) -> Optional[dict]:
    """Найти слот по названию во всех годах."""
    for year in _get_available_data_years():
        slot = find_slot_by_name(name, year)
        if slot:
            return slot
    return None


def dl_find_slot_by_name(name: str, year: int) -> Optional[dict]:
    """Алиас для find_slot_by_name (совместимость с admin.py)."""
    return find_slot_by_name(name, year)
