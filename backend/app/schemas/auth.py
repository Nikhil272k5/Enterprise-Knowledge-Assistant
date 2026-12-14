"""Auth / admin request and response models."""

from __future__ import annotations

import re
import uuid
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

_SLUG = re.compile(r"[^a-z0-9]+")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}$")


def _check_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 320 or not _EMAIL.match(value):
        raise ValueError("invalid email address")
    return value


# Normalised (lower-cased) email. Own validator so reserved TLDs such as .test are accepted.
EmailStr = Annotated[str, AfterValidator(_check_email)]


def slugify(value: str) -> str:
    return _SLUG.sub("-", value.lower()).strip("-")[:60] or "org"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(_Model):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=2, max_length=200)

    @field_validator("password")
    @classmethod
    def _complexity(cls, v: str) -> str:
        if not (re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v)):
            raise ValueError("password must contain lower-case, upper-case and digit characters")
        return v


class LoginRequest(_Model):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(_Model):
    refresh_token: str = Field(min_length=10, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    organization_id: uuid.UUID
    organization_name: str
    roles: list[str]
    groups: list[str]
    is_admin: bool


class CreateUserRequest(_Model):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(default_factory=lambda: ["employee"])
    group_ids: list[uuid.UUID] = Field(default_factory=list)


class GroupCreate(_Model):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _-]*$")
    description: str = Field(default="", max_length=500)


class GroupOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str


class AssignGroupsRequest(_Model):
    group_ids: list[uuid.UUID] = Field(max_length=50)


class AssignRolesRequest(_Model):
    roles: list[str] = Field(max_length=10)
