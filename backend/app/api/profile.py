from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth.dependencies import Database, active_user
from app.db.models import User
from app.schemas.profile import Profile, ProfileUpdate

PROFILE_PATH = "/api/v1/profile"
router = APIRouter(prefix=PROFILE_PATH, tags=["Profile"])
Owner = Annotated[User, Depends(active_user)]


@router.get("")
def get_profile(owner: Owner) -> Profile:
    return Profile.model_validate(owner)


@router.patch("")
def update_profile(changes: ProfileUpdate, owner: Owner, db: Database) -> Profile:
    for field, value in changes.model_dump(exclude_unset=True).items():
        setattr(owner, field, value)
    result = Profile.model_validate(owner)
    db.commit()
    return result
