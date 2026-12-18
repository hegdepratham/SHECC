import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    env: str
    secret_key: str
    database_url: str
    upload_dir: Path
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    admin_email: str
    admin_phone: str
    admin_password: str
    analysis_engine_bin: Path
    resend_api_key: str = ""
    auto_verify_signup: bool = False
    otp_ttl_seconds: int = 600
    jwt_ttl_seconds: int = 1800
    max_pfp_bytes: int = 512 * 1024


def load_settings() -> Settings:
    env = os.getenv("SHECC_ENV", "dev").strip().lower()
    secret = os.getenv("SHECC_SECRET_KEY", "").strip()
    if env == "prod" and (not secret or len(secret) < 24):
        raise RuntimeError("SHECC_SECRET_KEY must be >= 24 characters in prod mode.")
    if not secret:
        secret = "dev-only-ephemeral-secret-change-in-prod-shecc"

    db_url = os.getenv("SHECC_DATABASE_URL", f"sqlite:///{(ROOT_DIR / 'server' / 'shecc_dev.db').as_posix()}").strip()
    if db_url.startswith("postgres://"):
        db_url = "postgresql+psycopg://" + db_url[len("postgres://"):]
    elif db_url.startswith("postgresql://") and "+psycopg" not in db_url:
        db_url = "postgresql+psycopg://" + db_url[len("postgresql://"):]

    up_dir = Path(os.getenv("SHECC_UPLOAD_DIR", str(ROOT_DIR / "server" / "uploads")))
    eng_env = os.getenv("SHECC_ANALYSIS_ENGINE_BIN", "").strip()
    if eng_env:
        eng_bin = Path(eng_env)
    else:
        win_bin = ROOT_DIR / "chess_clone.exe"
        lin_bin = ROOT_DIR / "chess_clone"
        eng_bin = win_bin if win_bin.exists() else lin_bin

    smtp_user = os.getenv("SHECC_SMTP_USER", "").strip()
    return Settings(
        env=env,
        secret_key=secret,
        database_url=db_url,
        upload_dir=up_dir,
        smtp_host=os.getenv("SHECC_SMTP_HOST", "smtp.gmail.com").strip(),
        smtp_port=int(os.getenv("SHECC_SMTP_PORT", "587")),
        smtp_user=smtp_user,
        smtp_password=os.getenv("SHECC_SMTP_PASSWORD", "").strip(),
        smtp_from=os.getenv("SHECC_SMTP_FROM", smtp_user or "noreply@shecc.local").strip(),
        admin_email=os.getenv("SHECC_ADMIN_EMAIL", "ptm@shecc.local").strip().lower(),
        admin_phone=os.getenv("SHECC_ADMIN_PHONE", "+910000000000").strip(),
        admin_password=os.getenv("SHECC_ADMIN_PASSWORD", "").strip(),
        analysis_engine_bin=eng_bin,
        resend_api_key=os.getenv("SHECC_RESEND_API_KEY", "").strip(),
        auto_verify_signup=os.getenv("SHECC_AUTO_VERIFY_SIGNUP", "").strip().lower() in ("1", "true", "yes"),
    )
