from typing import Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.security import password_hasher
from app.db.models import User


def create_account(db: Session, email: str, password: str, role: Literal["user", "admin"]) -> User | None:
    return db.scalar(
        insert(User)
        .values(email=email, password_hash=password_hasher.hash(password), role=role)
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )
