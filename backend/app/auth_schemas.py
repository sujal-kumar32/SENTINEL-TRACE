import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OverseerRegistration(StrictModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    confirm_password: str = Field(min_length=12, max_length=128)
    organisation_name: str = Field(min_length=2, max_length=160)
    organisation_type: Literal["school", "university", "business", "ngo", "other"]

    @field_validator("email")
    @classmethod
    def normalized_email(cls, value):
        return normalize_email(value)

    @field_validator("full_name")
    @classmethod
    def cleaned_name(cls, value):
        return validate_full_name(value)

    @model_validator(mode="after")
    def matching_passwords(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class ClientRegistration(StrictModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    confirm_password: str = Field(min_length=12, max_length=128)
    invitation_token: str = Field(min_length=32, max_length=128)

    @field_validator("email")
    @classmethod
    def normalized_email(cls, value):
        return normalize_email(value)

    @field_validator("full_name")
    @classmethod
    def cleaned_name(cls, value):
        return validate_full_name(value)

    @model_validator(mode="after")
    def matching_passwords(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class LoginRequest(StrictModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalized_email(cls, value):
        return normalize_email(value)


class InvitationRequest(StrictModel):
    email: EmailStr


class DeviceCredentialRequest(StrictModel):
    device_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


class DeviceRegistration(StrictModel):
    device_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    display_name: str | None = Field(default=None, max_length=120)
    owner_user_id: str | None = Field(default=None, max_length=64)


class DeviceUpdate(StrictModel):
    display_name: str | None = Field(default=None, max_length=120)
    owner_user_id: str | None = Field(default=None, max_length=64)


class EnrolmentCodeRequest(StrictModel):
    owner_user_id: str | None = Field(default=None, min_length=1, max_length=64)
    ttl_minutes: int | None = Field(default=None, ge=5, le=60)


class CollectorMetadata(StrictModel):
    computer_name: str | None = Field(default=None, min_length=1, max_length=120)
    hostname: str | None = Field(
        default=None, max_length=253, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    operating_system: str | None = Field(default=None, min_length=1, max_length=120)
    collector_version: str | None = Field(
        default=None, max_length=32, pattern=r"^[A-Za-z0-9._+-]+$",
    )


    @field_validator("computer_name", "operating_system")
    @classmethod
    def printable_label(cls, value):
        if value is not None:
            value = value.strip()
            if not value or not value.isprintable():
                raise ValueError("Expected a printable label.")
        return value


class DeviceEnrolmentRequest(CollectorMetadata):
    code: SecretStr = Field(min_length=1, max_length=96)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_full_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned or not re.fullmatch(r"[\w .,'-]{1,120}", cleaned):
        raise ValueError("Enter a valid name.")
    return cleaned
