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

# Pesquisa no conteúdo (texto dos ficheiros). Tipos separados por vírgulas; só os que têm extrator (por agora pdf).
CONTENT_TYPES: tuple[str, ...] = tuple(
    t.strip().lstrip('.').casefold() for t in config('CONTENT_TYPES', default='pdf').split(',') if t.strip(' .')
)
CONTENT_INDEX_PATH: Path = Path(config('CONTENT_INDEX_PATH', default=str(INDEX_PATH.with_name('content.db'))))
CONTENT_MAX_MB: int = config('CONTENT_MAX_MB', default=50, cast=int)  # ficheiros maiores não se leem
CONTENT_MAX_CHARS: int = config('CONTENT_MAX_CHARS', default=500_000, cast=int)  # texto guardado por ficheiro
CONTENT_TIMEOUT_SECONDS: int = config('CONTENT_TIMEOUT_SECONDS', default=60, cast=int)  # por ficheiro
# Máximo de resultados encontrados pelo conteúdo: cada excerto relê o texto do ficheiro (200 ≈ 0,5 s).
CONTENT_MAX_RESULTS: int = config('CONTENT_MAX_RESULTS', default=200, cast=int)

MAX_RESULTS: int = config('MAX_RESULTS', default=5000, cast=int)

# Miniaturas do cartão "Visualizar" (primeira página dos PDF e imagens). Ver app/preview.py.
PREVIEW_CACHE_DIR: Path = Path(config('PREVIEW_CACHE_DIR', default=str(INDEX_PATH.with_name('thumbs'))))
PREVIEW_MAX_MB: int = config('PREVIEW_MAX_MB', default=50, cast=int)  # ficheiros maiores ficam sem miniatura
PREVIEW_TIMEOUT_SECONDS: int = config('PREVIEW_TIMEOUT_SECONDS', default=20, cast=int)  # por ficheiro
PREVIEW_MAX_CACHED: int = config('PREVIEW_MAX_CACHED', default=20_000, cast=int)  # ~25 KB cada

# Opções do filtro "Tipo": Nome=ext,ext;Nome=ext;... (pela ordem do menu). Ver fs.parse_file_types.
# Com um só tipo, o menu fica fixo nele e todas as pesquisas o usam.
DEFAULT_FILE_TYPES = (
    'PDF=pdf;Word=doc,docx,odt,rtf;Excel=xls,xlsx,xlsm,csv,ods;PowerPoint=ppt,pptx,odp;'
    'Imagens=jpg,jpeg,png,gif,bmp,tif,tiff,heic;Email=msg,eml;Compactados=zip,rar,7z;Texto=txt'
)
FILE_TYPES: str = config('FILE_TYPES', default=DEFAULT_FILE_TYPES)
SEARCH_TIMEOUT_SECONDS: int = config('SEARCH_TIMEOUT_SECONDS', default=120, cast=int)

# Pastas proibidas (JSON). Sem ficheiro, ou vazio, nada é bloqueado. Ver app/blocked.py.
BLOCKED_FOLDERS_FILE: Path = Path(config('BLOCKED_FOLDERS_FILE', default='config/blocked.json'))

# Login. SECRET_KEY assina o cookie de sessão: obrigatória, longa e aleatória; mudá-la termina todas as sessões.
SECRET_KEY: str = config('SECRET_KEY', default='')
SESSION_HOURS: int = config('SESSION_HOURS', default=8, cast=int)
# Cookie só por HTTPS: False em desenvolvimento (túnel em http://localhost), True em produção.
COOKIE_SECURE: bool = config('COOKIE_SECURE', default=True, cast=bool)
# Forma de validar as credenciais: 'mock' (utilizadores de teste) ou 'kerberos' (contas do AD).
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
# Vazio (por omissão): prova do KDC por U2U, sem SPN. Preenchido: por esse SPN da conta de serviço.
KERBEROS_SERVICE_PRINCIPAL: str = config('KERBEROS_SERVICE_PRINCIPAL', default='')
KERBEROS_SERVICE_USER: str = config('KERBEROS_SERVICE_USER', default='')
KERBEROS_SERVICE_PASSWORD: str = config('KERBEROS_SERVICE_PASSWORD', default='')
KERBEROS_SERVICE_SALT: str = config('KERBEROS_SERVICE_SALT', default='')  # só se o AD usar outro sal
KERBEROS_TIMEOUT: int = config('KERBEROS_TIMEOUT', default=10, cast=int)

# Permissões de cada utilizador nos ficheiros (ver app/access.py): antes de mostrar o conteúdo, confirma no servidor
# de ficheiros, com o bilhete do utilizador, se ele o pode ler. Só com o login AD (AUTH_BACKEND=kerberos).
FILE_ACCESS_CHECK: bool = config('FILE_ACCESS_CHECK', default=AUTH_BACKEND == 'kerberos', cast=bool)
# Servidor de ficheiros: nome=ip (o nome dá o bilhete cifs/<nome>; liga-se pelo IP)
FILE_SERVER: str = config('FILE_SERVER', default='ndgfs01.psm.local=10.250.30.11')

# Limite de tentativas por conta: abaixo do bloqueio do AD (5 falhas em 30 min)
LOGIN_MAX_FAILURES: int = config('LOGIN_MAX_FAILURES', default=3, cast=int)
LOGIN_WINDOW_MINUTES: int = config('LOGIN_WINDOW_MINUTES', default=30, cast=int)
