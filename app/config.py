"""Configuração da aplicação, lida do `.env` e das variáveis de ambiente."""

from pathlib import Path
from zoneinfo import ZoneInfo

from decouple import config

DEBUG: bool = config('DEBUG', default=False, cast=bool)

ROOT_DIR: Path = Path(config('ROOT_DIR', default='/data'))
UNC_PREFIX: str = config('UNC_PREFIX', default='')
TIMEZONE: ZoneInfo = ZoneInfo(config('TIMEZONE', default='Europe/Lisbon'))

INDEX_PATH: Path = Path(config('INDEX_PATH', default='var/index.db'))
REINDEX_MINUTES: int = config('REINDEX_MINUTES', default=30, cast=int)
INDEX_ENABLED: bool = config('INDEX_ENABLED', default=True, cast=bool)

MAX_RESULTS: int = config('MAX_RESULTS', default=5000, cast=int)
SEARCH_TIMEOUT_SECONDS: int = config('SEARCH_TIMEOUT_SECONDS', default=120, cast=int)

# Pastas proibidas (JSON). Sem ficheiro, ou vazio, nada é bloqueado. Ver app/blocked.py.
BLOCKED_FOLDERS_FILE: Path = Path(config('BLOCKED_FOLDERS_FILE', default='config/blocked.json'))
