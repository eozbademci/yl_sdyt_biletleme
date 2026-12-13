"""JWT doğrulama ve rol kontrolü. Token'ı yalnızca Auth servisi üretir; diğer servisler burada doğrular."""
import os
from dataclasses import dataclass

import jwt
from fastapi import Depends, Request

from .errors import ApiError

_BEARER = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class Principal:
    id: int
    email: str
    role: str


def current_user(request: Request) -> Principal:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "Bearer token gerekli", headers=_BEARER)
    try:
        claims = jwt.decode(
            token,
            os.environ["JWT_SECRET"],
            algorithms=["HS256"],
            issuer=os.environ.get("JWT_ISSUER", "sdyt-auth-service"),
            options={"require": ["exp", "sub", "role", "iss"]},
        )
    except jwt.ExpiredSignatureError:
        raise ApiError(401, "Token süresi dolmuş", headers=_BEARER)
    except jwt.InvalidTokenError:
        raise ApiError(401, "Geçersiz token", headers=_BEARER)
    return Principal(id=int(claims["sub"]), email=claims.get("email", ""), role=claims["role"])


def require_role(*roles: str):
    """Kullanım: user: Principal = Depends(require_role("ADMIN"))"""

    def dependency(user: Principal = Depends(current_user)) -> Principal:
        if user.role not in roles:
            raise ApiError(403, f"Bu işlem için gereken rol: {', '.join(roles)}")
        return user

    return dependency
