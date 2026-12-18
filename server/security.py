import hashlib
import hmac
import io
import json
import re
import secrets
import smtplib
import time
import urllib.request
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import jwt
from PIL import Image

from .config import Settings

USERNAME_RE = re.compile(r"^[a-z0-9_]{5,24}$")
EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")
PHONE_RE = re.compile(r"^\+[1-9]\d{9,14}$")


def normalize_username(raw: str, allow_admin_ptm: bool = False) -> str:
    u = raw.strip().lower()
    if u == "ptm":
        if not allow_admin_ptm:
            raise ValueError("Username 'ptm' is reserved for admin.")
        return u
    if not USERNAME_RE.match(u):
        raise ValueError("Username must be 5-24 lowercase letters, digits, or underscores.")
    return u


def normalize_email(raw: str) -> str:
    e = raw.strip().lower()
    if not EMAIL_RE.match(e) or len(e) > 254:
        raise ValueError("Invalid email address format.")
    return e


def normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[\s\-().]", "", raw.strip())
    if not cleaned.startswith("+") and cleaned.isdigit() and len(cleaned) == 10:
        # Default country code fallback? Require explicit '+' so numbers are globally unambiguous
        raise ValueError("Phone number must include country code (e.g. +919876543210).")
    if not PHONE_RE.match(cleaned):
        raise ValueError("Invalid phone number; use E.164 format (e.g. +919876543210).")
    return cleaned


def validate_password_strength(pw: str) -> None:
    if len(pw) < 8 or len(pw) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")


def hash_password(password: str) -> str:
    validate_password_strength(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)
    return f"pbkdf2_sha256$310000${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, iter_s, salt_hex, dk_hex = stored_hash.split("$", 3)
        if alg != "pbkdf2_sha256":
            return False
        iters = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except Exception:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return hmac.compare_digest(candidate, expected)


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(challenge_id: str, code: str, secret_key: str) -> str:
    msg = f"{challenge_id}:{code.strip()}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_otp_hash(challenge_id: str, code: str, stored_hash: str, secret_key: str) -> bool:
    cand = hash_otp(challenge_id, code, secret_key)
    return hmac.compare_digest(cand, stored_hash)


def create_access_token(user_id: str, username: str, role: str, token_version: int, settings: Settings) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "usr": username,
        "role": role,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=settings.jwt_ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str, settings: Settings) -> dict:
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])


class SlidingWindowLimiter:
    """In-memory rate limiter for auth, OTP & sensitive endpoints."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        dq = self._events[key]
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= max_requests:
            return False
        dq.append(now)
        return True


class EmailOtpDispatcher:
    """Sends real SMTP Email OTP when configured; captures dev-preview OTP only outside prod."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.dev_outbox: dict[str, str] = {}

    def send_otp(self, recipient_email: str, purpose: str, code: str) -> str | None:
        subject = f"SHECC Security Code ({purpose})"
        body_text = (
            f"Your SHECC verification code is: {code}\n"
            f"This code expires in {self.settings.otp_ttl_seconds // 60} minutes.\n"
            "If you did not request this, ignore this email."
        )

        # Prefer HTTPS email API (works on Render free tier where outbound SMTP port 587 is blocked).
        if self.settings.resend_api_key:
            payload = json.dumps({
                "from": self.settings.smtp_from or "onboarding@resend.dev",
                "to": [recipient_email],
                "subject": subject,
                "text": body_text,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=payload,
                headers={
                    "Authorization": f"Bearer {self.settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"Resend API failed with HTTP {resp.status}.")
            return None

        if self.settings.smtp_user and self.settings.smtp_password:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = self.settings.smtp_from
            msg["To"] = recipient_email
            msg.set_content(body_text)
            with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=10) as smtp:
                smtp.starttls()
                smtp.login(self.settings.smtp_user, self.settings.smtp_password)
                smtp.send_message(msg)
            return None

        if self.settings.env == "prod":
            raise RuntimeError(
                "No email provider configured on server. Set SHECC_RESEND_API_KEY (recommended on Render), "
                "or SHECC_SMTP_USER/PASSWORD, or SHECC_AUTO_VERIFY_SIGNUP=true."
            )

        self.dev_outbox[f"{recipient_email}:{purpose}"] = code
        return code


def sanitize_and_save_pfp(raw_bytes: bytes, upload_dir: Path, max_bytes: int = 512 * 1024) -> str:
    """
    Validate magic/image integrity, strip EXIF & embedded scripts via Pillow re-encoding,
    crop/resize to 256x256 PNG, and store under a random UUID filename.
    """
    if not raw_bytes:
        raise ValueError("Empty file.")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"Profile picture exceeds {max_bytes // 1024} KB limit.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.format not in ("PNG", "JPEG", "WEBP"):
                raise ValueError("Only PNG, JPEG, and WEBP avatars are allowed.")
            rgb = img.convert("RGB")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Invalid or corrupted image file.") from e

    # Center square crop and resize cleanly without keeping metadata
    w, h = rgb.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    cropped = rgb.crop((left, top, left + side, top + side)).resize((256, 256), Image.Resampling.LANCZOS)

    pfp_dir = upload_dir / "pfp"
    pfp_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{uuid.uuid4().hex}.png"
    out_path = pfp_dir / fname
    cropped.save(out_path, format="PNG", optimize=True)
    return fname
