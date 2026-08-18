from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GoogleAuthRequest(BaseModel):
    """Body sent by NextAuth's signIn callback after it has already verified
    the Google id token itself (plan §3A) — the backend trusts this profile
    because it only ever reaches this endpoint via the server-side callback,
    not directly from the browser."""

    email: EmailStr
    google_sub: str
    full_name: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str | None
    role: str
    auth_provider: str
    credit_balance_paise: int
