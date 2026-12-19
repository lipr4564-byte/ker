import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ===== БОТ =====
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
BOT_USERNAME = os.getenv("BOT_USERNAME", "GenericBot")

# ===== ЧАТЫ =====
GROUP_ID = int(os.getenv("GROUP_ID", "-1000000000000"))
TOPIC_ID = int(os.getenv("TOPIC_ID", "1"))
LOG_CHAT_ID = int(os.getenv("LOG_CHAT_ID", "-1000000000000"))

# ===== ВЛАДЕЛЕЦ =====
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "@username")

STAFF = {
    "Владелец": os.getenv("STAFF_OWNER", "@username"),
    "Совладелец": os.getenv("STAFF_CO", "@username"),
    "Регистратор": f"@{os.getenv('BOT_USERNAME', 'GenericBot')}",
    "Картограф": os.getenv("STAFF_CART", "@username"),
}

# ===== ОГРАНИЧЕНИЯ =====
MAX_RELOCATIONS = int(os.getenv("MAX_RELOCATIONS", "2"))
REQUEST_COOLDOWN_SECONDS = max(0, int(os.getenv("REQUEST_COOLDOWN_SECONDS", "60")))
REQUEST_TTL_HOURS = int(os.getenv("REQUEST_TTL_HOURS", "24"))
TIMEZONE_OFFSET_HOURS = int(os.getenv("TIMEZONE_OFFSET_HOURS", "3"))

SUPPORT_BOT = os.getenv("SUPPORT_BOT", "@SupportBot")
PROJECT_CHANNEL = os.getenv("PROJECT_CHANNEL", "@ProjectChannel")

# ===== ГОДЫ =====
DATA_YEARS = [1914, 1920, 1936, 1939, 1950, 1962, 1979, 1991, 2001, 2008, 2014, 2022, 2025, 2026]
DEFAULT_YEAR = int(os.getenv("DEFAULT_YEAR", "1939"))

# ===== ФАЙЛЫ =====
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.getenv("DATA_DIR", "data"))
DATA_FILE = os.path.join(DATA_DIR, "countries.txt")
INTERESTING_FILE = os.path.join(DATA_DIR, "interesting.txt")
YEAR_MAP_FILE = os.path.join(DATA_DIR, "year_map.txt")
CONQUERED_FILE = os.path.join(DATA_DIR, "conquered.json")
DB_FILE = os.path.join(DATA_DIR, "database.json")
USERS_FILE = os.path.join(DATA_DIR, "users.json")
WIPE_FILE = os.path.join(DATA_DIR, "wipe.json")
REQUESTS_FILE = os.path.join(DATA_DIR, "requests.json")
LOG_FILE = os.path.join(DATA_DIR, "bot.log")
