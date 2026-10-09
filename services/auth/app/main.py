import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sdyt_common.correlation import CorrelationIdMiddleware
from sdyt_common.errors import ApiError, UTF8JSONResponse, install_error_handlers
from sdyt_common.logging_setup import setup_logging
from sdyt_common.security import Principal, current_user, require_role

from . import config
from .db import Base, SessionLocal, engine, get_db, wait_for_db
from .models import User
from .schemas import LoginRequest, RegisterRequest, TokenResponse, UserOut
from .tokens import create_access_token, hash_password, verify_password

setup_logging(config.SERVICE_NAME)
log = logging.getLogger("auth")


def seed_admin() -> None:
    email = config.ADMIN_EMAIL.lower()
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email)) is None:
            db.add(User(email=email, password_hash=hash_password(config.ADMIN_PASSWORD),
                        full_name="Sistem Yöneticisi", role="ADMIN"))
            db.commit()
            log.info("admin seeded", extra={"fields": {"email": email}})


@asynccontextmanager
async def lifespan(_: FastAPI):
    wait_for_db()
    Base.metadata.create_all(engine)
    seed_admin()
    yield


app = FastAPI(title="Auth Service", version="1.0.0", lifespan=lifespan,
              default_response_class=UTF8JSONResponse)
app.add_middleware(CorrelationIdMiddleware)
install_error_handlers(app)


@app.get("/health", include_in_schema=False)
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/api/v1/auth/register", status_code=201, response_model=UserOut, tags=["auth"])
def register(body: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise ApiError(409, "Bu e-posta adresi zaten kayıtlı", code="email-taken")

    user = User(email=email, password_hash=hash_password(body.password),
                full_name=body.full_name, role="STUDENT")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "Bu e-posta adresi zaten kayıtlı", code="email-taken")

    log.info("user registered", extra={"fields": {"userId": user.id}})
    response.headers["Location"] = f"/api/v1/users/{user.id}"
    return user


@app.post("/api/v1/auth/login", response_model=TokenResponse, tags=["auth"])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        log.info("login failed")
        raise ApiError(401, "E-posta veya şifre hatalı", code="invalid-credentials")

    log.info("login succeeded", extra={"fields": {"userId": user.id, "role": user.role}})
    return TokenResponse(access_token=create_access_token(user), expires_in=config.JWT_TTL_SECONDS)


@app.get("/api/v1/auth/me", response_model=UserOut, tags=["auth"])
def me(principal: Principal = Depends(current_user), db: Session = Depends(get_db)):
    user = db.get(User, principal.id)
    if user is None:
        raise ApiError(401, "Kullanıcı artık mevcut değil")
    return user


@app.get("/api/v1/users", response_model=list[UserOut], tags=["users"])
def list_users(_: Principal = Depends(require_role("ADMIN")), db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.id)).all()
