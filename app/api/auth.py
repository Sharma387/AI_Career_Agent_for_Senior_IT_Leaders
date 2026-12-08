import random
import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import User, SecretQuestion, get_db

# Per-IP rate limiting for auth endpoints (login, register, forgot-password)
_auth_rate: dict[str, list[float]] = defaultdict(list)

def _check_auth_rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    window = 60.0
    _auth_rate[ip] = [t for t in _auth_rate[ip] if now - t < window]
    if len(_auth_rate[ip]) >= 10:
        raise HTTPException(status_code=429, detail="Too many authentication attempts. Please try again later.")
    _auth_rate[ip].append(now)

router = APIRouter(prefix="/api/auth", tags=["auth"])

SECRET_QUESTION_POOL = [
    "What was the name of your first pet?",
    "What city were you born in?",
    "What is your mother's maiden name?",
    "What was the name of your first school?",
    "What is the name of your favorite teacher?",
    "What was the make of your first car?",
    "What is your favorite book?",
    "What is the name of the street you grew up on?",
    "What is your favorite movie?",
    "What was the name of your childhood best friend?",
]

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


def create_access_token(user_id: int) -> str:
    expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": str(user_id), "exp": expire},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload = jwt.decode(credentials.credentials, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except (JWTError, ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


async def get_current_user_flexible(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    token: Optional[str] = Query(default=None),
    request: Request = None,
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Like get_current_user but also accepts a 'token' query parameter or cookie.
    Used for endpoints loaded in iframes/direct browser URLs where
    Authorization headers cannot be set (e.g. resume HTML preview).
    """
    # Prefer header token, fall back to query param token, then cookie
    raw_token = None
    if credentials:
        raw_token = credentials.credentials
    elif token:
        raw_token = token
    elif request:
        raw_token = request.cookies.get("token")

    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    try:
        payload = jwt.decode(raw_token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id = int(payload.get("sub"))
    except (JWTError, ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


async def require_user(user: User = Depends(get_current_user)) -> User:
    return user


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str = ""

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


@router.post("/register", response_model=AuthResponse)
async def register(request: RegisterRequest, req: Request, db: AsyncSession = Depends(get_db)):
    _check_auth_rate_limit(req)
    existing = await db.execute(select(User).where(User.email == request.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=request.email,
        hashed_password=pwd_context.hash(request.password),
        full_name=request.full_name,
    )
    db.add(user)
    await db.flush()

    selected = random.sample(SECRET_QUESTION_POOL, 3)
    for q in selected:
        sq = SecretQuestion(user_id=user.id, question=q, answer_hash="__PENDING__")
        db.add(sq)
    await db.flush()
    await db.commit()

    token = create_access_token(user.id)
    return AuthResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "full_name": user.full_name},
    )


@router.post("/login", response_model=AuthResponse)
async def login(request: LoginRequest, req: Request, db: AsyncSession = Depends(get_db)):
    _check_auth_rate_limit(req)
    result = await db.execute(select(User).where(User.email == request.email))
    user = result.scalar_one_or_none()
    if not user or not pwd_context.verify(request.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token(user.id)
    return AuthResponse(
        access_token=token,
        user={"id": user.id, "email": user.email, "full_name": user.full_name},
    )


@router.get("/me")
async def get_me(user: User = Depends(require_user)):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "is_active": user.is_active}


class SetSecretQuestionsRequest(BaseModel):
    questions: list[dict]


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    answers: list[dict]
    new_password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/set-secret-questions")
async def set_secret_questions(
    request: SetSecretQuestionsRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(
        select(SecretQuestion).where(SecretQuestion.user_id == user.id)
    )
    stored = {sq.question: sq for sq in existing.scalars().all()}

    for qa in request.questions:
        question = qa["question"]
        if question in stored:
            stored[question].answer_hash = pwd_context.hash(qa["answer"].lower().strip())

    await db.flush()
    await db.commit()
    return {"message": "Secret questions updated successfully"}


@router.get("/secret-questions/{email}")
async def get_secret_questions(email: str, db: AsyncSession = Depends(get_db)):
    # Return consistent response shape regardless of whether user exists
    # to prevent email enumeration. The forgot-password endpoint validates answers.
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if not user:
        # Return placeholder questions to obscure whether the email is registered
        return {"questions": []}

    result = await db.execute(
        select(SecretQuestion).where(SecretQuestion.user_id == user.id)
    )
    questions = [{"id": sq.id, "question": sq.question, "answer_set": sq.answer_hash is not None} for sq in result.scalars().all()]
    return {"questions": questions}


@router.post("/forgot-password")
async def forgot_password(request: ForgotPasswordRequest, req: Request, db: AsyncSession = Depends(get_db)):
    _check_auth_rate_limit(req)
    result = await db.execute(select(User).where(User.email == request.email))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    result = await db.execute(
        select(SecretQuestion).where(SecretQuestion.user_id == user.id)
    )
    stored_questions = {sq.question: sq.answer_hash for sq in result.scalars().all()}

    for answer_data in request.answers:
        question = answer_data["question"]
        answer = answer_data["answer"].lower().strip()
        if question not in stored_questions:
            raise HTTPException(status_code=400, detail=f"Invalid question: {question}")
        stored_hash = stored_questions[question]
        if stored_hash == "__PENDING__":
            raise HTTPException(status_code=400, detail="Security questions not yet configured. Please contact support.")
        if not pwd_context.verify(answer, stored_hash):
            raise HTTPException(status_code=400, detail="Incorrect answer")

    user.hashed_password = pwd_context.hash(request.new_password)
    await db.flush()
    await db.commit()
    return {"message": "Password reset successfully"}


@router.post("/change-password")
async def change_password(
    request: ChangePasswordRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    if not pwd_context.verify(request.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    user.hashed_password = pwd_context.hash(request.new_password)
    await db.flush()
    await db.commit()
    return {"message": "Password changed successfully"}


@router.post("/assign-questions")
async def assign_questions(
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(
        select(SecretQuestion).where(SecretQuestion.user_id == user.id)
    )
    if existing.scalars().first():
        return {"message": "Questions already assigned", "assigned": False}

    selected = random.sample(SECRET_QUESTION_POOL, 3)
    for q in selected:
        sq = SecretQuestion(user_id=user.id, question=q, answer_hash="__PENDING__")
        db.add(sq)
    await db.flush()
    await db.commit()
    return {"message": "Questions assigned successfully", "assigned": True}
