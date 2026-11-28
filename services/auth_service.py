"""Login, password hashing (bcrypt) and the password policy."""

import re

import bcrypt
from sqlalchemy.orm import Session

from database.audit import record, set_actor
from database.models import User, utcnow

# Same message for unknown email and wrong password, so logins don't reveal which emails exist.
LOGIN_FAILED = "Invalid email or password"
MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:  # malformed hash in the database
        return False


def password_problem(password: str) -> str | None:
    """None if the password is acceptable, otherwise what is wrong with it."""
    if len(password or "") < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number"
    return None


class AuthService:
    def __init__(self, db: Session):
        self.db = db

    def authenticate_user(self, email: str, password: str) -> tuple[User | None, str]:
        """Return (user, message). user is None when login fails. Every attempt is audited."""
        email = email.strip().lower()
        user = self.db.query(User).filter(User.email == email).first()
        if not user or not verify_password(password, user.password_hash):
            set_actor(user.id if user else None)
            record(self.db, "login_failed", "users", label=email[:200])
            self.db.commit()
            return None, LOGIN_FAILED
        set_actor(user.id)
        if not user.is_active:
            record(
                self.db, "login_failed", "users", label=f"{email} (deactivated)", entity_id=user.id
            )
            self.db.commit()
            return None, "This account has been deactivated. Contact your administrator."
        user.last_login = utcnow()
        record(self.db, "login", "users", label=user.username, entity_id=user.id)
        self.db.commit()
        return user, "Authentication successful"
