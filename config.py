import os


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
IS_VERCEL = bool(os.environ.get("VERCEL"))
DEFAULT_DB_PATH = (
    "/tmp/campussphere.db"
    if IS_VERCEL
    else os.path.join(BASE_DIR, "instance", "campussphere.db")
)


class Config:
    """Base configuration for CampusSphere."""

    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "dev-campussphere-secret-key-change-in-production"
    )
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{DEFAULT_DB_PATH}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"timeout": 15, "check_same_thread": False},
    }
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    WTF_CSRF_TIME_LIMIT = 7200


class TestConfig(Config):
    """Isolated configuration for pytest runs."""

    TESTING = True
    WTF_CSRF_ENABLED = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
