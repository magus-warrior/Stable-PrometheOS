import json
import os
from pathlib import Path
from typing import Type

from dotenv import load_dotenv


def get_env_path() -> Path:
    """Return the location of the HomeAuto env file outside the repo."""

    env_override = os.getenv("HOMEAUTO_ENV_FILE")
    if env_override:
        return Path(env_override).expanduser()

    xdg_config = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))
    return xdg_config / "homeauto" / ".env"


def _load_dotenv() -> None:
    """Load environment variables from the configured external env file."""

    env_path = get_env_path()
    if not env_path.exists():
        base_dir = Path(__file__).resolve().parent.parent
        repo_root = base_dir.parent
        example_path = repo_root / ".env.example"
        if example_path.exists():
            env_path.parent.mkdir(parents=True, exist_ok=True)
            env_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")
    if env_path.exists():
        load_dotenv(env_path)

    # Fallback to default search behavior to support nested invocations.
    load_dotenv()


_load_dotenv()


class BaseConfig:
    """Base configuration with default paths."""

    BASE_DIR = Path(__file__).resolve().parent.parent
    DB_PATH = BASE_DIR / "homeauto.db"
    CFG_FILE = BASE_DIR / "config.json"
    BACKUP_CFG_FILE = BASE_DIR / "docs" / "sample_config.json"
    BACKUP_DIR = BASE_DIR / "backup"
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DB_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "changeme"
    TESTING = False
    IGNORE_LOCKS = False
    SHUTDOWN_TIMEOUT = 5.0

    @classmethod
    def load(cls: Type["BaseConfig"]):
        """Return a config object loaded from env vars or config.json."""
        cfg = cls()
        repo_root = cfg.BASE_DIR.parent

        def resolve(path: Path) -> Path:
            return path if path.is_absolute() else repo_root / path

        cfg.DB_PATH = resolve(Path(os.getenv("DB_PATH", cfg.DB_PATH)))
        cfg.CFG_FILE = resolve(Path(os.getenv("CFG_FILE", cfg.CFG_FILE)))
        cfg.BACKUP_CFG_FILE = resolve(Path(os.getenv("BACKUP_CFG_FILE", cfg.BACKUP_CFG_FILE)))
        cfg.BACKUP_DIR = resolve(Path(os.getenv("BACKUP_DIR", cfg.BACKUP_DIR)))
        cfg.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        cfg.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        cfg.SECRET_KEY = os.getenv("SECRET_KEY", cfg.SECRET_KEY)
        default_db_uri = f"sqlite:///{cfg.DB_PATH}"
        env_db_uri = os.getenv("SQLALCHEMY_DATABASE_URI", "").strip()
        sample_default_uri = f"sqlite:///{BaseConfig.DB_PATH}"

        if env_db_uri and env_db_uri != sample_default_uri:
            if env_db_uri.startswith("sqlite:///"):
                sqlite_path = Path(env_db_uri.replace("sqlite:///", "", 1))
                sqlite_path = resolve(sqlite_path)
                cfg.SQLALCHEMY_DATABASE_URI = f"sqlite:///{sqlite_path}"
            else:
                cfg.SQLALCHEMY_DATABASE_URI = env_db_uri
        else:
            cfg.SQLALCHEMY_DATABASE_URI = default_db_uri
        cfg.IGNORE_LOCKS = os.getenv("IGNORE_LOCKS", str(cfg.IGNORE_LOCKS)).lower() in (
            "1",
            "true",
            "yes",
        )
        try:
            cfg.SHUTDOWN_TIMEOUT = float(
                os.getenv("HOMEAUTO_SHUTDOWN_TIMEOUT", cfg.SHUTDOWN_TIMEOUT)
            )
        except (TypeError, ValueError):
            cfg.SHUTDOWN_TIMEOUT = float(cfg.SHUTDOWN_TIMEOUT)
        try:
            data = json.loads(cfg.CFG_FILE.read_text())
            app_cfg = data.get("app", {})
            cfg.SECRET_KEY = app_cfg.get("SECRET_KEY", cfg.SECRET_KEY)
            cfg.SQLALCHEMY_DATABASE_URI = app_cfg.get(
                "SQLALCHEMY_DATABASE_URI", cfg.SQLALCHEMY_DATABASE_URI
            ) or default_db_uri
            cfg.IGNORE_LOCKS = app_cfg.get("IGNORE_LOCKS", cfg.IGNORE_LOCKS)
            cfg.SHUTDOWN_TIMEOUT = app_cfg.get("SHUTDOWN_TIMEOUT", cfg.SHUTDOWN_TIMEOUT)
        except Exception:
            pass
        return cfg

    def as_dict(self) -> dict:
        return {
            "BASE_DIR": self.BASE_DIR,
            "DB_PATH": self.DB_PATH,
            "CFG_FILE": self.CFG_FILE,
            "BACKUP_CFG_FILE": self.BACKUP_CFG_FILE,
            "BACKUP_DIR": self.BACKUP_DIR,
            "SQLALCHEMY_DATABASE_URI": self.SQLALCHEMY_DATABASE_URI,
            "SQLALCHEMY_TRACK_MODIFICATIONS": self.SQLALCHEMY_TRACK_MODIFICATIONS,
            "SECRET_KEY": self.SECRET_KEY,
            "TESTING": self.TESTING,
            "IGNORE_LOCKS": self.IGNORE_LOCKS,
            "SHUTDOWN_TIMEOUT": self.SHUTDOWN_TIMEOUT,
        }


class DevelopmentConfig(BaseConfig):
    """Configuration for development."""


class TestingConfig(BaseConfig):
    """Configuration used during unit tests."""

    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


class ProductionConfig(BaseConfig):
    """Production configuration."""


def load_config(config_class: Type[BaseConfig] = DevelopmentConfig) -> BaseConfig:
    return config_class.load()
