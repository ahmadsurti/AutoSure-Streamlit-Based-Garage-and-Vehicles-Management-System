"""Staff accounts: create, change role, deactivate, reset and change passwords."""

import re

from sqlalchemy.orm import Session

from database.models import Role, Technician, User
from services.auth_service import hash_password, password_problem, verify_password
from utils.validators import validate_email

_USERNAME = re.compile(r"^[a-z][a-z0-9_.-]{2,29}$")


class UserService:
    def __init__(self, db: Session):
        self.db = db

    # ── Queries ──────────────────────────────────────────────────────────────

    def get_all(self) -> list[User]:
        return self.db.query(User).order_by(User.is_active.desc(), User.full_name).all()

    def get_by_id(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def unlinked_technicians(self) -> list[Technician]:
        """Technician records that don't have a login yet."""
        linked = {u.technician_id for u in self.db.query(User) if u.technician_id}
        return [
            t
            for t in self.db.query(Technician)
            .filter(Technician.is_active.is_(True))
            .order_by(Technician.name)
            if t.id not in linked
        ]

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        username: str,
        email: str,
        full_name: str,
        role: str,
        password: str,
        technician_id: int | None = None,
    ) -> tuple[User | None, str]:
        """Create a login. A technician without an existing record gets a new Technician."""
        username, email, full_name = (
            username.strip().lower(),
            email.strip().lower(),
            full_name.strip(),
        )
        if not full_name:
            return None, "Full name is required"
        if not _USERNAME.match(username):
            return None, "Username: 3-30 characters, starting with a letter (a-z, 0-9, _ . -)"
        ok, msg = validate_email(email)
        if not ok:
            return None, msg
        if role not in set(Role):
            return None, f"Role must be one of: {', '.join(Role)}"
        if problem := password_problem(password):
            return None, problem
        if self.db.query(User).filter(User.username == username).first():
            return None, "That username is taken"
        if self.db.query(User).filter(User.email == email).first():
            return None, "A user with that email already exists"

        user = User(
            username=username,
            email=email,
            full_name=full_name,
            role=role,
            password_hash=hash_password(password),
            is_active=True,
        )
        if role == Role.TECHNICIAN:
            user.technician = (
                self.db.get(Technician, technician_id)
                if technician_id
                else Technician(name=full_name)
            )
        self.db.add(user)
        self.db.commit()
        return user, f"User {username} created"

    def update(
        self, user_id: int, actor_id: int, role: str | None = None, is_active: bool | None = None,
        full_name: str | None = None,
    ) -> tuple[User | None, str]:  # fmt: skip
        """Change role, name or active flag, with guard rails against locking everyone out."""
        user = self.get_by_id(user_id)
        if not user:
            return None, "User not found"
        new_role = role or user.role
        new_active = user.is_active if is_active is None else is_active
        if new_role not in set(Role):
            return None, f"Role must be one of: {', '.join(Role)}"
        if user_id == actor_id and (new_role != user.role or not new_active):
            return None, "You can't change your own role or deactivate yourself"
        losing_admin = user.role == Role.ADMIN and (new_role != Role.ADMIN or not new_active)
        if losing_admin and self._active_admin_count() <= 1:
            return None, "There must always be at least one active admin"

        user.role, user.is_active = new_role, new_active
        if full_name and full_name.strip():
            user.full_name = full_name.strip()
        if new_role == Role.TECHNICIAN and not user.technician:
            user.technician = Technician(name=user.full_name)
        self.db.commit()
        return user, f"{user.username} updated"

    def reset_password(self, user_id: int, new_password: str) -> tuple[bool, str]:
        """Admin sets a new password (e.g. the user forgot theirs)."""
        user = self.get_by_id(user_id)
        if not user:
            return False, "User not found"
        if problem := password_problem(new_password):
            return False, problem
        user.password_hash = hash_password(new_password)
        self.db.commit()
        return True, f"Password reset for {user.username}"

    def change_own_password(self, user_id: int, current: str, new: str) -> tuple[bool, str]:
        user = self.get_by_id(user_id)
        if not user or not verify_password(current, user.password_hash):
            return False, "Current password is incorrect"
        if current == new:
            return False, "The new password must be different"
        if problem := password_problem(new):
            return False, problem
        user.password_hash = hash_password(new)
        self.db.commit()
        return True, "Password changed"

    def _active_admin_count(self) -> int:
        return self.db.query(User).filter(User.role == Role.ADMIN, User.is_active.is_(True)).count()
