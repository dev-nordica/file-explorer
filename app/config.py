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

# Login. SECRET_KEY assina o cookie de sessão: obrigatória, longa e aleatória; mudá-la termina todas as sessões.
SECRET_KEY: str = config('SECRET_KEY', default='')
SESSION_HOURS: int = config('SESSION_HOURS', default=8, cast=int)
# Cookie só por HTTPS: False em desenvolvimento (túnel em http://localhost), True em produção.
COOKIE_SECURE: bool = config('COOKIE_SECURE', default=True, cast=bool)
# Forma de validar as credenciais. Por agora só 'mock' (um utilizador de teste); depois, o login da API.
AUTH_BACKEND: str = config('AUTH_BACKEND', default='mock')
# Utilizadores de teste (mock): utilizador:empresa:palavra-passe, separados por ;
AUTH_MOCK_USERS: str = config('AUTH_MOCK_USERS', default='')

# Login no Active Directory por Kerberos (AUTH_BACKEND=kerberos); ver app/ad.py
KERBEROS_REALM: str = config('KERBEROS_REALM', default='PSM.LOCAL')
# Controladores de domínio, por ordem: nome=ip (o nome dá o SPN ldap/<nome>; o container não resolve psm.local)
KERBEROS_DCS: str = config(
    'KERBEROS_DCS', default='ndgdc01.psm.local=10.250.30.10,ndgsagetstdb01.psm.local=10.250.30.30'
)
# Prova de que o KDC é verdadeiro: SPN registado na conta de serviço e as credenciais dessa conta
KERBEROS_VERIFY_KDC: bool = config('KERBEROS_VERIFY_KDC', default=True, cast=bool)
KERBEROS_SERVICE_PRINCIPAL: str = config('KERBEROS_SERVICE_PRINCIPAL', default='HTTP/explorer.psm.local')
KERBEROS_SERVICE_USER: str = config('KERBEROS_SERVICE_USER', default='')
KERBEROS_SERVICE_PASSWORD: str = config('KERBEROS_SERVICE_PASSWORD', default='')
KERBEROS_SERVICE_SALT: str = config('KERBEROS_SERVICE_SALT', default='')  # só se o AD usar outro sal
KERBEROS_TIMEOUT: int = config('KERBEROS_TIMEOUT', default=10, cast=int)

# Limite de tentativas por conta: abaixo do bloqueio do AD (5 falhas em 30 min)
LOGIN_MAX_FAILURES: int = config('LOGIN_MAX_FAILURES', default=3, cast=int)
LOGIN_WINDOW_MINUTES: int = config('LOGIN_WINDOW_MINUTES', default=30, cast=int)
