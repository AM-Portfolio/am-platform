from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from am_identity.services.tool_access import ToolAccess, get_tool_access
from am_identity.deps import get_identity_provider
from am_identity.email.rate_limit import enforce_rate_limit
from am_identity.providers.interface import IIdentityProvider
from am_identity.services.login_recording import record_token_login
from am_identity.schemas.auth import (
    AppleTokenRequest,
    ChangePasswordRequest,
    GoogleAuthURLRequest,
    GoogleAuthURLResponse,
    GoogleCallbackRequest,
    GoogleTokenRequest,
    HandoffExchangeRequest,
    HandoffMintRequest,
    HandoffMintResponse,
    LoginRequest,
    LogoutRequest,
    OTPLoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    ResendVerifyEmailRequest,
    TokenResponse,
    VerifyEmailConfirmRequest,
    VerifyEmailConfirmResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: RegisterRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    await enforce_rate_limit(request, name="register", limit=10)
    return await provider.create_user(payload)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    tokens = await provider.authenticate(
        payload.username, payload.password, platform=payload.platform
    )
    record_token_login(request, tokens, platform=payload.platform)
    return tokens


@router.post("/login/otp")
async def login_otp(
    payload: OTPLoginRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.authenticate_otp(payload.username, payload.otp)


@router.post("/google/url", response_model=GoogleAuthURLResponse)
async def google_auth_url(
    payload: GoogleAuthURLRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.build_google_auth_url(
        payload.redirect_uri,
        referral_code=payload.referral_code,
        device_id=payload.device_id,
    )


@router.post("/google/callback", response_model=TokenResponse)
async def google_callback(
    payload: GoogleCallbackRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    tokens = await provider.authenticate_google(
        payload.code,
        payload.state,
        payload.redirect_uri,
        referral_code=payload.referral_code,
        device_id=payload.device_id,
    )
    record_token_login(request, tokens, platform="web")
    return tokens


@router.post("/idp/{idp_provider}/url", response_model=GoogleAuthURLResponse)
@router.post("/social/{idp_provider}/url", response_model=GoogleAuthURLResponse)
async def idp_auth_url(
    idp_provider: str,
    payload: GoogleAuthURLRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.build_idp_auth_url(
        idp_provider,
        payload.redirect_uri,
        referral_code=payload.referral_code,
        device_id=payload.device_id,
    )


@router.post("/idp/{idp_provider}/callback", response_model=TokenResponse)
@router.post("/social/{idp_provider}/callback", response_model=TokenResponse)
async def idp_callback(
    idp_provider: str,
    payload: GoogleCallbackRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    tokens = await provider.authenticate_idp(
        idp_provider,
        payload.code,
        payload.state,
        payload.redirect_uri,
        referral_code=payload.referral_code,
        device_id=payload.device_id,
    )
    record_token_login(request, tokens, platform="web")
    return tokens


@router.post("/handoff/mint", response_model=HandoffMintResponse)
async def mint_handoff(
    payload: HandoffMintRequest,
    authorization: str | None = Header(default=None),
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    token = payload.access_token
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing access token for handoff mint",
        )
    return await provider.mint_handoff(
        access_token=token,
        refresh_token=payload.refresh_token,
        expires_in=payload.expires_in,
        token_type=payload.token_type,
    )


@router.post("/handoff/exchange", response_model=TokenResponse)
async def exchange_handoff(
    payload: HandoffExchangeRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.exchange_handoff(payload.code)


@router.post("/google/token", response_model=TokenResponse)
async def google_token(
    payload: GoogleTokenRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    tokens = await provider.authenticate_google_token(
        payload.id_token,
        referral_code=payload.referral_code,
        device_id=payload.device_id,
    )
    record_token_login(request, tokens, platform="web")
    return tokens


@router.post("/apple/token", response_model=TokenResponse)
async def apple_token(
    payload: AppleTokenRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    await enforce_rate_limit(request, name="apple_token", limit=20)
    tokens = await provider.authenticate_apple_token(
        payload.id_token,
        given_name=payload.given_name,
        family_name=payload.family_name,
    )
    record_token_login(request, tokens, platform="ios")
    return tokens


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    payload: RefreshRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.refresh_token(payload.refresh_token, payload.client_id)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: LogoutRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    await provider.revoke_token(payload.refresh_token, payload.client_id)


@router.post("/password-reset", status_code=status.HTTP_202_ACCEPTED)
async def password_reset(
    payload: PasswordResetRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    await enforce_rate_limit(request, name="password-reset", limit=5)
    # Always 202 to avoid email enumeration.
    await provider.send_password_reset_email(payload.email)
    return {"status": "accepted"}


@router.post("/password-reset/confirm", status_code=status.HTTP_200_OK)
async def password_reset_confirm(
    payload: PasswordResetConfirmRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
    tools: ToolAccess = Depends(get_tool_access),
):
    result = await provider.confirm_password_reset(
        new_password=payload.new_password,
        token=payload.token,
        code=payload.code,
    )
    await tools.end(user_id=result.get("user_id"))
    return result


@router.post("/verify-email/resend", status_code=status.HTTP_202_ACCEPTED)
async def resend_verify_email(
    payload: ResendVerifyEmailRequest,
    request: Request,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    await enforce_rate_limit(request, name="verify-email-resend", limit=5)
    # Always 202 to avoid email enumeration.
    users = await provider.list_users(email=payload.email, first=0, max_results=1)
    if users:
        await provider.send_verify_email(users[0]["id"])
    return {"status": "accepted"}


@router.post(
    "/verify-email/confirm",
    status_code=status.HTTP_200_OK,
    response_model=VerifyEmailConfirmResponse,
)
async def confirm_verify_email(
    payload: VerifyEmailConfirmRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
):
    return await provider.confirm_verify_email(token=payload.token, code=payload.code)


@router.post("/change-password", status_code=status.HTTP_200_OK)
async def change_password(
    payload: ChangePasswordRequest,
    provider: IIdentityProvider = Depends(get_identity_provider),
    tools: ToolAccess = Depends(get_tool_access),
):
    result = await provider.change_password(
        username=str(payload.email),
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    await tools.end(email=str(payload.email))
    return result
