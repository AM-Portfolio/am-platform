from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, model_validator

AcquisitionSource = Literal[
    "google",
    "youtube",
    "instagram",
    "facebook",
    "x",
    "linkedin",
    "college",
    "referral",
    "friends_family",
    "online_community",
    "blog_news",
    "other",
]


class UserProfileResponse(BaseModel):
    sub: str
    email: EmailStr | None = None
    preferred_username: str | None = None
    given_name: str | None = None
    family_name: str | None = None
    roles: list[str] = []
    settings: dict[str, Any] = {}
    deletion_pending: bool = False
    account_restored: bool = False
    acquisition_source: str | None = None
    acquisition_source_detail: str | None = None
    referral_code: str | None = None


class AccountDeletionRequest(BaseModel):
    feedback: str


class UpdateUserSettingsRequest(BaseModel):
    settings: dict[str, Any]


class UpdateAcquisitionRequest(BaseModel):
    acquisition_source: AcquisitionSource
    acquisition_source_detail: str | None = Field(default=None, max_length=500)
    platform: Literal["web", "ios", "android"] | None = None

    @model_validator(mode="after")
    def _require_detail_for_other(self) -> "UpdateAcquisitionRequest":
        detail = (self.acquisition_source_detail or "").strip()
        if self.acquisition_source == "other":
            if not detail:
                raise ValueError(
                    "acquisition_source_detail is required when source is other"
                )
            self.acquisition_source_detail = detail
        else:
            self.acquisition_source_detail = None
        return self
