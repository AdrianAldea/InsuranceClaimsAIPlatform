"""The signed-in person, as the API sees them. The web app asks this once after sign-in, so it
shows the screens for the same role that the API will check."""

from fastapi import APIRouter

from claims_api.auth import CurrentUser
from claims_api.schemas import MeRead

router = APIRouter(tags=["sign-in"])


@router.get("/me")
def me(user: CurrentUser) -> MeRead:
    return MeRead(
        name=user.name,
        full_name=user.full_name or user.name,
        role=user.role,
        policies=list(user.policies),
    )
