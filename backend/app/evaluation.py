from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import EvalTokenRequest, LoginResponse
from app.security import create_access_token

router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


def build_eval_user(data: EvalTokenRequest) -> User:
    return User(
        email=None,
        password_hash=None,
        is_eval=True,
        city=data.city,
        address=None,
        lat=None,
        lng=None,
        diet=data.diet,
        allergens=data.allergens,
        default_budget=data.budget,
    )


@router.post("/token", response_model=LoginResponse)
def create_eval_token(
    data: EvalTokenRequest,
    db: Session = Depends(get_db),
):
    user = build_eval_user(data)

    with db.begin():
        db.add(user)
        db.flush()
        token = create_access_token(user.id)
        response = LoginResponse(token=token)

    return response
