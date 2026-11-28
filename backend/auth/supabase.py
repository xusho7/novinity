"""Verify Supabase user access tokens for the Applications API."""

from functools import lru_cache
import logging
import os
import re
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt


logger = logging.getLogger("uvicorn.error")
bearer = HTTPBearer(auto_error=False)
ASYMMETRIC_ALGORITHMS = {"ES256", "RS256"}


@lru_cache(maxsize=1)
def signing_keys(issuer: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", lifespan=300, timeout=5)


def require_application_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    unauthorized = HTTPException(
        status_code=401,
        detail="A valid sign-in is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    project_url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    algorithm = os.environ.get("SUPABASE_JWT_ALGORITHM", "").strip()
    if (not re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co", project_url)
            or algorithm not in ASYMMETRIC_ALGORITHMS):
        raise unauthorized

    issuer = f"{project_url}/auth/v1"
    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != algorithm or not isinstance(header.get("kid"), str) or not header["kid"]:
            raise unauthorized
        key = signing_keys(issuer).get_signing_key(header["kid"])
        if key.algorithm_name != algorithm:
            raise unauthorized
        claims = jwt.decode(
            token, key=key.key, algorithms=[algorithm], issuer=issuer, audience="authenticated",
            options={"require": ["iss", "aud", "exp", "sub", "role"]},
        )
        if (claims["role"] != "authenticated" or claims.get("is_anonymous", False) is not False
                or type(claims["exp"]) is not int):
            raise unauthorized
        return UUID(claims["sub"])
    except jwt.PyJWKClientConnectionError:
        logger.warning("Supabase signing keys could not be fetched.")
        raise unauthorized from None
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        raise unauthorized from None
