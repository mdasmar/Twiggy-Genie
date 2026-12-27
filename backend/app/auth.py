from dataclasses import dataclass, field
from secrets import token_hex

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_db
from app.models import User
from app.schemas import (
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    RegisterResponse,
    UserProfileResponse,
    UserProfileUpdate,
)
from app.security import create_access_token, hash_password, verify_access_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


DUMMY_HASH = hash_password(token_hex(32))
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid or missing authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    user_id = verify_access_token(credentials.credentials)
    if user_id is None:
        raise unauthorized

    user = db.get(User, user_id)
    if user is None:
        raise unauthorized

    return user


def authenticate_user(data: LoginRequest, db: Session) -> User | None:
    statement = select(User).where(
        User.email == data.email.lower(),
        User.is_eval.is_(False),
    )

    user = db.scalar(statement)
    password = data.password.get_secret_value()

    if user is None or user.password_hash is None:
        verify_password(password, DUMMY_HASH)
        return None

    if not verify_password(password, user.password_hash):
        return None

    return user


def build_user(data: RegisterRequest) -> User:
    return User(
        email=data.email.lower(),
        password_hash=hash_password(data.password.get_secret_value()),
        is_eval=False,
        city=data.city,
        address=data.address,
        lat=data.lat,
        lng=data.lng,
        diet=data.diet,
        allergens=data.allergens,
        default_budget=data.default_budget,
    )


@router.post("/register", response_model=RegisterResponse, status_code=201)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    user = build_user(data)
    try:
        with db.begin():
            db.add(user)
            db.flush()
            response = RegisterResponse.model_validate(user)
    except IntegrityError as error:
        if (
            error.orig.sqlstate == "23505"
            and error.orig.diag.constraint_name == "users_email_key"
        ):
            raise HTTPException(
                status_code=409, detail="Unable to register this email"
            ) from None
        raise

    return response


@router.post("/login", response_model=LoginResponse)
def login(data: LoginRequest, db: Session = Depends(get_db)):
    user = authenticate_user(data, db)

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    token = create_access_token(user.id)

    return LoginResponse(token=token)


@router.get("/me", response_model=UserProfileResponse)
def get_profile(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserProfileResponse)
def update_profile(
    data: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    updates = data.model_dump(exclude_unset=True)

    city_changed = updates.get("city", current_user.city) != current_user.city
    address_changed = updates.get("address", current_user.address) != current_user.address
    if (city_changed or address_changed) and "lat" not in updates:
        updates.update(lat=None, lng=None)

    for field, value in updates.items():
        setattr(current_user, field, value)

    db.flush()
    response = UserProfileResponse.model_validate(current_user)
    db.commit()

    return response


@dataclass(frozen=True)
class ChatIdentity:
    token: str = field(repr=False)
    preferences: dict = field(repr=False)


def verified_chat_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> ChatIdentity:
    # Release the authentication connection before a long-running MCP turn.
    with SessionLocal() as db:
        user = get_current_user(credentials, db)
        return ChatIdentity(credentials.credentials, {
            "city": user.city, "diet": user.diet, "allergens": user.allergens,
            "default_budget": user.default_budget,
        })


def verified_chat_token(identity: ChatIdentity = Depends(verified_chat_identity)) -> str:
    return identity.token
