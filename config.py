import json
import os
import logging
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv

WEBHOOK_EVENT_NAMES = (
    "download.started",
    "download.paused",
    "download.resumed",
    "download.rd_completed",
    "download.completed",
    "download.failed",
    "download.cancelled",
)

MAX_FOLDER_PRESETS = 50
MAX_FOLDER_PRESET_NAME_LENGTH = 64
MAX_FOLDER_PRESET_PATH_LENGTH = 1024


def _folder_presets(value, *, strict: bool = False):
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            if strict:
                raise ValueError("Folder presets must be a valid list") from exc
            logging.warning("Invalid FOLDER_PRESETS value; ignoring")
            return []
    if not isinstance(value, list):
        if strict:
            raise ValueError("Folder presets must be a list")
        logging.warning("Invalid folder_presets value; ignoring")
        return []
    if strict and len(value) > MAX_FOLDER_PRESETS:
        raise ValueError(f"At most {MAX_FOLDER_PRESETS} folder presets are allowed")

    presets = []
    seen_names = set()
    for item in value:
        if not isinstance(item, dict):
            if strict:
                raise ValueError("Each folder preset must include a name and path")
            continue
        name = str(item.get("name", "") or "").strip()
        path = str(item.get("path", "") or "").strip()
        if not name or not path:
            if strict:
                raise ValueError("Each folder preset requires both a name and a path")
            continue
        if "\x00" in name or "\x00" in path:
            if strict:
                raise ValueError("Folder preset name and path cannot contain null bytes")
            continue
        if len(name) > MAX_FOLDER_PRESET_NAME_LENGTH:
            if strict:
                raise ValueError(f"Folder preset name must be at most {MAX_FOLDER_PRESET_NAME_LENGTH} characters")
            name = name[:MAX_FOLDER_PRESET_NAME_LENGTH]
        if len(path) > MAX_FOLDER_PRESET_PATH_LENGTH:
            if strict:
                raise ValueError(f"Folder preset path must be at most {MAX_FOLDER_PRESET_PATH_LENGTH} characters")
            continue
        normalized_name = name.casefold()
        if normalized_name in seen_names:
            if strict:
                raise ValueError(f"Duplicate folder preset name: {name}")
            continue
        seen_names.add(normalized_name)
        presets.append({"name": name, "path": path})
        if not strict and len(presets) >= MAX_FOLDER_PRESETS:
            break
    return presets


def _webhook_events(value):
    if isinstance(value, list):
        values = value
    else:
        values = str(value or "").split(",")
    return [event.strip() for event in values if event.strip() in WEBHOOK_EVENT_NAMES]

# --- Configuration & Setup ---
# For frozen binaries, also load .env next to the exe and inside the data dir,
# so binary-only users can configure via files without a shell env.
# Precedence (OS env always wins): cwd/.env < exe-dir/.env < data-dir/.env
def _load_env_files():
    # Precedence (highest wins): OS env > data-dir/.env > exe-dir/.env > cwd/.env
    import copy as _copy

    try:
        from paths import exe_dir as _exe_dir, get_data_dir as _get_data_dir
    except ImportError:
        load_dotenv()
        return
    _os_env = _copy.deepcopy(os.environ)
    try:
        _exe_env = _exe_dir() / ".env"
        if _exe_env.is_file():
            load_dotenv(_exe_env, override=False)
    except OSError:
        pass
    # Re-resolve after exe .env (it may set RMT_DATA_DIR).
    try:
        _data_env = _get_data_dir() / ".env"
        if _data_env.is_file():
            load_dotenv(_data_env, override=True)
    except OSError:
        pass
    # Restore real OS env so file values never beat exported variables.
    for _key, _value in _os_env.items():
        os.environ[_key] = _value
    load_dotenv(override=False)


_load_env_files()

from paths import ensure_writable_or_fallback, get_data_dir, user_config_dir

DATA_DIR = ensure_writable_or_fallback(get_data_dir())

try:
    import tomllib as _toml_reader  # Python 3.11+
except ImportError:  # Python 3.8-3.10 (incl. the bundled venv)
    import tomli as _toml_reader
import tomli_w as _toml_writer

# Canonical (lowercase) keys stored in config.toml.
_CANONICAL_KEYS = {
    "rd_api_key": ("RD_API_KEY",),
    "download_folder": ("DOWNLOAD_FOLDER",),
    "folder_presets": ("FOLDER_PRESETS",),
    "max_concurrent": ("MAX_CONCURRENT", "MAX_CONCURRENT_DOWNLOADS"),
    "auto_retry_max": ("AUTO_RETRY_MAX",),
    "auto_retry_backoff_seconds": ("AUTO_RETRY_BACKOFF_SECONDS",),
    "auto_retry_max_backoff_seconds": ("AUTO_RETRY_MAX_BACKOFF_SECONDS",),
    "webhook_url": ("WEBHOOK_URL",),
    "webhook_token": ("WEBHOOK_TOKEN",),
    "webhook_events": ("WEBHOOK_EVENTS",),
    "app_password": ("APP_PASSWORD",),
    "prowlarr_url": ("PROWLARR_URL",),
    "prowlarr_api_key": ("PROWLARR_API_KEY",),
    "prowlarr_result_limit": ("PROWLARR_RESULT_LIMIT",),
    "torrentio_url": ("TORRENTIO_URL",),
    "torrentio_filter": ("TORRENTIO_FILTER",),
}

def _normalize_keys(values: dict) -> dict:
    """Keep only supported canonical TOML keys."""
    if not isinstance(values, dict):
        return {}
    return {
        key: values[key]
        for key in _CANONICAL_KEYS
        if key in values and values[key] not in (None, "")
    }


def _resolve_config_path() -> Path:
    """Explicit path > existing portable file > user config directory.

    Read order never orphans an existing file. When creating fresh, portable
    contexts (frozen exe or explicit RMT_DATA_DIR) default to
    <data_dir>/config.toml so the bundle stays self-contained; otherwise the
    OS user config directory is used.
    """
    for variable in ("RMT_CONFIG_FILE", "CONFIG_FILE"):
        override = os.getenv(variable)
        if override:
            path = Path(override).expanduser()
            if path.suffix.lower() != ".toml":
                target = path.with_suffix(".toml")
                logging.warning(
                    "%s points to %s; using %s instead (TOML only)",
                    variable, path, target,
                )
                try:
                    if path.is_file():
                        logging.warning(
                            "Existing %s will not be read; migrate its values to %s",
                            path, target,
                        )
                except OSError:
                    pass
                return target
            return path
    try:
        from paths import exe_dir, is_frozen

        frozen = is_frozen()
    except ImportError:  # pragma: no cover
        exe_dir = None  # type: ignore
        frozen = False
    try:
        data_toml = DATA_DIR / "config.toml"
        if data_toml.is_file():
            return data_toml
        if exe_dir is not None:
            exe_toml = exe_dir() / "config.toml"
            if exe_toml.is_file():
                return exe_toml
        if not frozen:
            cwd_toml = Path.cwd() / "config.toml"
            if cwd_toml.is_file():
                return cwd_toml
        user_toml = user_config_dir() / "config.toml"
        if user_toml.is_file():
            return user_toml
    except OSError:
        pass
    if os.getenv("RMT_DATA_DIR") or frozen:
        return DATA_DIR / "config.toml"
    return user_config_dir() / "config.toml"


_CONFIG_PATH = _resolve_config_path()


def _read_toml_file(path: Path) -> dict:
    try:
        with path.open("rb") as file:
            values = _toml_reader.load(file)
            return values if isinstance(values, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _load_saved_settings():
    return _normalize_keys(_read_toml_file(_CONFIG_PATH))


def _write_config_file(values: dict) -> None:
    """Atomically persist the TOML configuration file."""
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix="config-", suffix=".toml", dir=str(_CONFIG_PATH.parent)
    )
    try:
        with os.fdopen(fd, "wb") as file:
            _toml_writer.dump(values, file)
        os.replace(temporary, _CONFIG_PATH)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

_saved = _load_saved_settings()


def _setting(canonical: str, default=None):
    """Environment variables win over the config file.

    Model: defaults in code → config file → environment variables.
    """
    for env_name in (canonical.upper(), *_CANONICAL_KEYS.get(canonical, ())):
        env_value = os.getenv(env_name)
        if env_value not in (None, ""):
            return env_value
    value = _saved.get(canonical)
    return value if value not in (None, "") else default


def _safe_int(value, default: int, label: str) -> int:
    """Parse an int without crashing boot on bad env/file values."""
    try:
        return int(value)
    except (TypeError, ValueError):
        logging.warning("Invalid %s=%r; using default %r", label, value, default)
        return default


def _safe_float(value, default: float, label: str) -> float:
    """Parse a float without crashing boot on bad env values."""
    try:
        return float(value)
    except (TypeError, ValueError):
        logging.warning("Invalid %s=%r; using default %r", label, value, default)
        return default


RD_API_KEY = _setting("rd_api_key")
DOWNLOAD_FOLDER = _setting("download_folder", str(DATA_DIR / "downloads"))
FOLDER_PRESETS = _folder_presets(_setting("folder_presets", []))
SERVER_HOST = os.getenv("SERVER_HOST", "127.0.0.1")
SERVER_PORT = _safe_int(os.getenv("SERVER_PORT", 8000), 8000, "SERVER_PORT")
RELOAD = os.getenv("RELOAD", "False").lower() == "true"
MAX_CONCURRENT_DOWNLOADS = _safe_int(_setting("max_concurrent", "3"), 3, "MAX_CONCURRENT_DOWNLOADS")
AUTO_RETRY_MAX = max(0, _safe_int(_setting("auto_retry_max", 3), 3, "AUTO_RETRY_MAX"))
AUTO_RETRY_BACKOFF_SECONDS = max(0.0, _safe_float(_setting("auto_retry_backoff_seconds", 5), 5.0, "AUTO_RETRY_BACKOFF_SECONDS"))
AUTO_RETRY_MAX_BACKOFF_SECONDS = max(
    AUTO_RETRY_BACKOFF_SECONDS,
    _safe_float(_setting("auto_retry_max_backoff_seconds", 60), 60.0, "AUTO_RETRY_MAX_BACKOFF_SECONDS"),
)
WEBHOOK_URL = _setting("webhook_url", "")
WEBHOOK_TOKEN = _setting("webhook_token", "")
WEBHOOK_EVENTS = _webhook_events(_setting("webhook_events", "download.completed"))
CHUNK_SIZE = _safe_int(os.getenv("CHUNK_SIZE", str(1024 * 1024)), 1024 * 1024, "CHUNK_SIZE")  # 1MB default, tunable for NAS/SSD
MAX_MBPS = _safe_float(os.getenv("MAX_MBPS", "0") or 0, 0, "MAX_MBPS")  # 0 = unlimited global local-download cap
MIN_FREE_BYTES = _safe_int(os.getenv("MIN_FREE_BYTES", str(1024 * 1024 * 1024)), 1024 * 1024 * 1024, "MIN_FREE_BYTES")  # pause/fail below 1 GiB free
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
APP_VERSION = os.getenv("RMT_VERSION", os.getenv("APP_VERSION", "dev"))
TORRENTIO_URL = _setting("torrentio_url", "https://torrentio.strem.fun")
TORRENTIO_FILTER = _setting("torrentio_filter", "")
PROWLARR_URL = _setting("prowlarr_url", "")
PROWLARR_API_KEY = _setting("prowlarr_api_key", "")
try:
    PROWLARR_RESULT_LIMIT = int(_setting("prowlarr_result_limit", "20") or 20)
except (TypeError, ValueError):
    PROWLARR_RESULT_LIMIT = 20

# Basic Auth (Optional but recommended)
API_KEY = os.getenv("API_KEY") # Legacy header secret
# Shared household password: env wins, then config file, then legacy API_KEY.
# The setup wizard can set it; it applies live without a restart.
APP_PASSWORD = _setting("app_password") or API_KEY

# First-run mode: allow boot without an RD key so the setup wizard can save one.
# Previously this raised ValueError at import, which breaks frozen executables.
RD_CONFIGURED = bool(RD_API_KEY)
if not DOWNLOAD_FOLDER:
    DOWNLOAD_FOLDER = str(DATA_DIR / "downloads")

# Ensure download folder exists (best effort: an unwritable volume must not
# prevent boot; the setup wizard and disk guards surface it at runtime).
try:
    os.makedirs(os.path.expanduser(DOWNLOAD_FOLDER), exist_ok=True)
except OSError as exc:
    logging.warning("Could not create download folder %r: %s", DOWNLOAD_FOLDER, exc)


def is_configured() -> bool:
    """True once a Real-Debrid key has been provided via env or setup."""
    return bool(RD_API_KEY)

_TORRENTIO_SECRET_OPTIONS = {"realdebrid", "premiumize", "alldebrid", "debridlink", "offcloud", "torbox", "easydebrid", "putio"}


def _split_torrentio_filter(value):
    public, secrets = [], []
    for part in str(value or "").split("|"):
        if not part:
            continue
        key, separator, _ = part.partition("=")
        (secrets if separator and key.strip().lower() in _TORRENTIO_SECRET_OPTIONS else public).append(part)
    return public, secrets


def public_settings():
    """Return settings safe to send to the browser."""
    token = RD_API_KEY or ""
    prowlarr_token = PROWLARR_API_KEY or ""
    return {
        "rd_api_key_set": bool(token),
        "rd_api_key_hint": f"{'•' * max(0, len(token) - 4)}{token[-4:]}" if token else "",
        "download_folder": DOWNLOAD_FOLDER,
        "folder_presets": [dict(preset) for preset in FOLDER_PRESETS],
        "max_concurrent_downloads": MAX_CONCURRENT_DOWNLOADS,
        "auto_retry_max": AUTO_RETRY_MAX,
        "auto_retry_backoff_seconds": AUTO_RETRY_BACKOFF_SECONDS,
        "auto_retry_max_backoff_seconds": AUTO_RETRY_MAX_BACKOFF_SECONDS,
        "webhook_url": WEBHOOK_URL,
        "webhook_token_set": bool(WEBHOOK_TOKEN),
        "webhook_events": WEBHOOK_EVENTS,
        "auth_configured": bool(APP_PASSWORD),
        "app_password_set": bool(APP_PASSWORD),
        "torrentio_configured": bool(TORRENTIO_URL),
        "torrentio_url": TORRENTIO_URL,
        "torrentio_filter": "|".join(_split_torrentio_filter(TORRENTIO_FILTER)[0]),
        "torrentio_credentials_set": bool(_split_torrentio_filter(TORRENTIO_FILTER)[1]),
        "prowlarr_configured": bool(PROWLARR_URL),
        "prowlarr_url": PROWLARR_URL,
        "prowlarr_api_key_set": bool(prowlarr_token),
        "prowlarr_result_limit": PROWLARR_RESULT_LIMIT,
        "data_dir": str(DATA_DIR),
        "config_path": str(_CONFIG_PATH),
        "version": APP_VERSION,
        "setup_required": not bool(token),
        "max_mbps": MAX_MBPS,
    }


def _env_value(canonical: str):
    """Return the environment-provided value for a canonical key, if any."""
    for env_name in (canonical.upper(), *_CANONICAL_KEYS.get(canonical, ())):
        env_value = os.getenv(env_name)
        if env_value not in (None, ""):
            return env_value
    return None


def _validate_http_url(value: str, label: str) -> str:
    """Scheme/host validation for stored URLs (authenticated settings path).

    Deliberately scheme-only: stored webhook/Prowlarr/Torrentio URLs often
    target homelab LAN hosts. Pre-auth SSRF protection lives in
    main._validate_setup_webhook_destination.
    """
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{label} must use HTTP or HTTPS")
    return value


def update_settings(*, rd_api_key=None, download_folder=None, folder_presets=None,
                    max_concurrent_downloads=None, auto_retry_max=None,
                    auto_retry_backoff_seconds=None, auto_retry_max_backoff_seconds=None,
                    webhook_url=None, webhook_token=None,
                    webhook_events=None, app_password=None, prowlarr_url=None,
                    prowlarr_api_key=None, prowlarr_result_limit=None,
                    torrentio_url=None, torrentio_filter=None):
    """Validate and atomically persist mutable settings, updating this module.

    Only explicitly provided values (or values already in the file) are
    written to config.toml. Environment-provided values stay effective at
    runtime but are never copied into the file.
    """
    global RD_API_KEY, DOWNLOAD_FOLDER, FOLDER_PRESETS, MAX_CONCURRENT_DOWNLOADS, WEBHOOK_URL, WEBHOOK_TOKEN, WEBHOOK_EVENTS
    global AUTO_RETRY_MAX, AUTO_RETRY_BACKOFF_SECONDS, AUTO_RETRY_MAX_BACKOFF_SECONDS
    global APP_PASSWORD, PROWLARR_URL, PROWLARR_API_KEY, PROWLARR_RESULT_LIMIT, TORRENTIO_URL, TORRENTIO_FILTER
    file_token = _saved.get("rd_api_key", "")
    if rd_api_key is not None and rd_api_key.strip():
        file_token = rd_api_key.strip()
    if not (_env_value("rd_api_key") or file_token):
        raise ValueError("A Real-Debrid API key is required")
    file_folder = _saved.get("download_folder", "") or str(DATA_DIR / "downloads")
    if download_folder is not None:
        file_folder = download_folder.strip()
    eff_folder = _env_value("download_folder") or file_folder
    if not eff_folder:
        raise ValueError("Download folder cannot be empty")
    if max_concurrent_downloads is None:
        concurrency = int(_saved.get("max_concurrent", 3) or 3)
    else:
        concurrency = int(max_concurrent_downloads)
    if not 1 <= concurrency <= 20:
        raise ValueError("Concurrent downloads must be between 1 and 20")
    if auto_retry_max is None:
        saved_retry_max = _saved.get("auto_retry_max")
        file_auto_retry_max = 3 if saved_retry_max in (None, "") else int(saved_retry_max)
    else:
        file_auto_retry_max = int(auto_retry_max)
    if not 0 <= file_auto_retry_max <= 10:
        raise ValueError("Auto-retry attempts must be between 0 and 10")
    if auto_retry_backoff_seconds is None:
        saved_backoff = _saved.get("auto_retry_backoff_seconds")
        file_auto_retry_backoff = 5.0 if saved_backoff in (None, "") else float(saved_backoff)
    else:
        file_auto_retry_backoff = float(auto_retry_backoff_seconds)
    if not 1 <= file_auto_retry_backoff <= 300:
        raise ValueError("Auto-retry base backoff must be between 1 and 300 seconds")
    if auto_retry_max_backoff_seconds is None:
        saved_max_backoff = _saved.get("auto_retry_max_backoff_seconds")
        file_auto_retry_max_backoff = 60.0 if saved_max_backoff in (None, "") else float(saved_max_backoff)
    else:
        file_auto_retry_max_backoff = float(auto_retry_max_backoff_seconds)
    if not 1 <= file_auto_retry_max_backoff <= 3600:
        raise ValueError("Auto-retry max backoff must be between 1 and 3600 seconds")
    if file_auto_retry_max_backoff < file_auto_retry_backoff:
        raise ValueError("Auto-retry max backoff must be at least the base backoff")
    file_webhook_url = _saved.get("webhook_url", "")
    if webhook_url is not None:
        file_webhook_url = webhook_url.strip()
    if file_webhook_url:
        _validate_http_url(file_webhook_url, "Webhook URL")
    file_webhook_token = _saved.get("webhook_token", "")
    if webhook_token is not None:
        file_webhook_token = webhook_token.strip()
    if webhook_events is None:
        file_webhook_events = _webhook_events(_saved.get("webhook_events", ["download.completed"]))
    else:
        file_webhook_events = _webhook_events(webhook_events)
    new_password = _saved.get("app_password", "")
    if app_password is not None:
        # Empty string clears the stored password; None means "no change".
        new_password = app_password.strip()
    file_prowlarr_url = _saved.get("prowlarr_url", "")
    if prowlarr_url is not None:
        file_prowlarr_url = prowlarr_url.strip()
    if file_prowlarr_url:
        _validate_http_url(file_prowlarr_url, "Prowlarr URL")
    file_prowlarr_key = _saved.get("prowlarr_api_key", "")
    if prowlarr_api_key is not None:
        file_prowlarr_key = prowlarr_api_key.strip()
    if prowlarr_result_limit is None:
        file_prowlarr_limit = int(_saved.get("prowlarr_result_limit", 20) or 20)
    else:
        file_prowlarr_limit = int(prowlarr_result_limit)
    if not 1 <= file_prowlarr_limit <= 500:
        raise ValueError("Prowlarr result limit must be between 1 and 500")
    file_torrentio_url = _saved.get("torrentio_url", "") or "https://torrentio.strem.fun"
    if torrentio_url is not None:
        file_torrentio_url = torrentio_url.strip() or "https://torrentio.strem.fun"
    if file_torrentio_url:
        _validate_http_url(file_torrentio_url, "Torrentio URL")
    file_torrentio_filter = _saved.get("torrentio_filter", "")
    if torrentio_filter is not None:
        public, secrets = _split_torrentio_filter(torrentio_filter.strip())
        if not secrets:
            secrets = _split_torrentio_filter(file_torrentio_filter)[1]
        file_torrentio_filter = "|".join(public + secrets)
    if folder_presets is None:
        file_folder_presets = _folder_presets(_saved.get("folder_presets", []))
    else:
        file_folder_presets = _folder_presets(folder_presets, strict=True)
    Path(eff_folder).expanduser().mkdir(parents=True, exist_ok=True)
    values = {"rd_api_key": file_token, "download_folder": file_folder,
              "folder_presets": list(file_folder_presets), "max_concurrent": concurrency,
              "auto_retry_max": file_auto_retry_max,
              "auto_retry_backoff_seconds": file_auto_retry_backoff,
              "auto_retry_max_backoff_seconds": file_auto_retry_max_backoff,
              "webhook_url": file_webhook_url, "webhook_token": file_webhook_token,
              "webhook_events": list(file_webhook_events),
              "app_password": new_password, "prowlarr_url": file_prowlarr_url,
              "prowlarr_api_key": file_prowlarr_key, "prowlarr_result_limit": file_prowlarr_limit,
              "torrentio_url": file_torrentio_url, "torrentio_filter": file_torrentio_filter}
    _write_config_file(values)
    _saved.clear()
    _saved.update(_normalize_keys(values))
    RD_API_KEY = _setting("rd_api_key")
    DOWNLOAD_FOLDER = str(Path((_setting("download_folder") or str(DATA_DIR / "downloads"))).expanduser())
    FOLDER_PRESETS = _folder_presets(_setting("folder_presets", []))
    MAX_CONCURRENT_DOWNLOADS = int(_setting("max_concurrent", 3) or 3)
    AUTO_RETRY_MAX = max(0, _safe_int(_setting("auto_retry_max", 3), 3, "AUTO_RETRY_MAX"))
    AUTO_RETRY_BACKOFF_SECONDS = max(
        0.0, _safe_float(_setting("auto_retry_backoff_seconds", 5), 5.0, "AUTO_RETRY_BACKOFF_SECONDS")
    )
    AUTO_RETRY_MAX_BACKOFF_SECONDS = max(
        AUTO_RETRY_BACKOFF_SECONDS,
        _safe_float(_setting("auto_retry_max_backoff_seconds", 60), 60.0, "AUTO_RETRY_MAX_BACKOFF_SECONDS"),
    )
    WEBHOOK_URL, WEBHOOK_TOKEN = _setting("webhook_url", ""), _setting("webhook_token", "")
    WEBHOOK_EVENTS = _webhook_events(_setting("webhook_events", "download.completed"))
    APP_PASSWORD = _setting("app_password") or API_KEY
    if app_password is not None and (os.getenv("APP_PASSWORD") or API_KEY):
        logging.warning("APP_PASSWORD is provided via environment; the stored file value is ignored while env is set.")
    PROWLARR_URL = _setting("prowlarr_url", "")
    PROWLARR_API_KEY = _setting("prowlarr_api_key", "")
    PROWLARR_RESULT_LIMIT = int(_setting("prowlarr_result_limit", 20) or 20)
    TORRENTIO_URL = _setting("torrentio_url", "https://torrentio.strem.fun")
    TORRENTIO_FILTER = _setting("torrentio_filter", "")
    return public_settings()

# Setup basic logging
log_level = getattr(logging, LOG_LEVEL, logging.INFO)
logging.basicConfig(level=log_level, format='%(asctime)s - %(levelname)s - [%(name)s] - %(message)s')
# Set httpx logger level higher to avoid verbose connection pool messages
logging.getLogger("httpx").setLevel(logging.WARNING)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'downloads.db'}")
LOG_FILE = os.getenv("LOG_FILE", str(DATA_DIR / "rmt-debrid.log"))
