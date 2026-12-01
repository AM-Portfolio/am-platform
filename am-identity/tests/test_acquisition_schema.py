import pytest
from pydantic import ValidationError

from am_identity.schemas.user import UpdateAcquisitionRequest


@pytest.mark.parametrize(
    "source",
    [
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
    ],
)
def test_acquisition_sources_accepted_without_detail(source: str) -> None:
    req = UpdateAcquisitionRequest(acquisition_source=source, platform="web")
    assert req.acquisition_source == source
    assert req.acquisition_source_detail is None


def test_other_requires_detail() -> None:
    with pytest.raises(ValidationError):
        UpdateAcquisitionRequest(acquisition_source="other", platform="web")


def test_other_with_detail() -> None:
    req = UpdateAcquisitionRequest(
        acquisition_source="other",
        acquisition_source_detail="  podcast  ",
        platform="android",
    )
    assert req.acquisition_source_detail == "podcast"


def test_unknown_source_rejected() -> None:
    with pytest.raises(ValidationError):
        UpdateAcquisitionRequest(acquisition_source="tiktok", platform="web")
