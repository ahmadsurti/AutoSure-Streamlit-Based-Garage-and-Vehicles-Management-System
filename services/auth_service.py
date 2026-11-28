"""Login and password hashing (bcrypt)."""

import bcrypt
from sqlalchemy.orm import Session

from database.models import User, utcnow

# Same message for unknown email and wrong password, so logins don't reveal which emails exist.
LOGIN_FAILED = "Invalid email or password"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:  # malformed hash in the database
        return False


class AuthService:
    def __init__(self, db: Session):
        self.db = db

    def authenticate_user(self, email: str, password: str) -> tuple[User | None, str]:
        """Return (user, message). user is None when login fails."""
        user = self.db.query(User).filter(User.email == email.strip().lower()).first()
        if not user or not verify_password(password, user.password_hash):
            return None, LOGIN_FAILED
        if not user.is_active:
            return None, "This account has been deactivated. Contact your administrator."
        user.last_login = utcnow()
        self.db.commit()
        return user, "Authentication successful"
