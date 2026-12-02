import secrets
from datetime import datetime, timedelta, timezone

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import APIRouter, Depends, HTTPException, status
from typing import List, Dict, Any
from sqlalchemy import select, or_, func
from sqlalchemy.ext.asyncio import AsyncSession
from web3 import Web3

from database import get_db
from ..models.roles import Role, get_available_roles
from ..services.jwt_handler import create_access_token, verify_password, hash_password
from ..models.models import (
    User,
    WalletNonce,
    UserCreate,
    UserLogin,
    UserResponse,
    TokenResponse,
    RoleUpdate,
    UserProfileUpdate,
    WalletNonceRequest,
    WalletNonceResponse,
    WalletVerifyRequest,
    WalletVerifyResponse,
)
from ..services.dependencies import get_current_user, require_roles

WALLET_NONCE_TTL_MINUTES = 5


def _normalize_eth_address(address: str) -> str:
    try:
        return Web3.to_checksum_address(address.strip())
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Ethereum wallet address format.",
        ) from exc

auth_router = APIRouter(prefix="/auth", tags=["Authentication & Roles"])
user_router = APIRouter(prefix="/users", tags=["User Role Management"])


@auth_router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_user(payload: UserCreate, db: AsyncSession = Depends(get_db)):
    """Register a new TokenEstate user with initial role assignment in PostgreSQL."""
    clean_email = payload.email.strip().lower()
    clean_username = payload.username.strip().lower()

    existing_email = await db.execute(
        select(User).where(func.lower(User.email) == clean_email)
    )
    if existing_email.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists.",
        )

    existing_username = await db.execute(
        select(User).where(func.lower(User.username) == clean_username)
    )
    if existing_username.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this username already exists.",
        )

    user = User(
        username=payload.username.strip(),
        email=clean_email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name or payload.username,
        role=payload.role.value if hasattr(payload.role, "value") else str(payload.role),
        wallet_address="",
        wallet_verified=False,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token({
        "sub": user.email,
        "user_id": user.id,
        "role": user.role,
        "wallet_address": user.wallet_address or "",
    })

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=user.to_response(),
    )


@auth_router.post("/login", response_model=TokenResponse)
async def login_user(payload: UserLogin, db: AsyncSession = Depends(get_db)):
    """Authenticate user with username/email and password against PostgreSQL, returning JWT."""
    ident = payload.username_or_email.strip().lower()

    result = await db.execute(
        select(User).where(
            or_(func.lower(User.username) == ident, func.lower(User.email) == ident)
        )
    )
    user = result.scalar_one_or_none()

    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username/email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is currently inactive",
        )

    token = create_access_token({
        "sub": user.email,
        "user_id": user.id,
        "role": user.role,
        "wallet_address": user.wallet_address or "",
    })

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=user.to_response(),
    )


@auth_router.get("/me", response_model=UserResponse)
async def get_my_profile(current_user: User = Depends(get_current_user)):
    """Fetch current authenticated user profile from DB using Bearer JWT."""
    return current_user.to_response()


@auth_router.patch("/profile", response_model=UserResponse)
async def update_my_profile(
    body: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update current user's profile information (full_name) in PostgreSQL.
    Wallet addresses must be associated via cryptographic signature verification.
    """
    if body.full_name is not None:
        current_user.full_name = body.full_name.strip()

    await db.commit()
    await db.refresh(current_user)
    return current_user.to_response()


@auth_router.post("/wallet/nonce", response_model=WalletNonceResponse)
async def request_wallet_nonce(
    body: WalletNonceRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate a single-use SIWE-style nonce for MetaMask wallet ownership verification."""
    checksum_address = _normalize_eth_address(body.wallet_address)

    existing = await db.execute(
        select(User).where(
            func.lower(User.wallet_address) == checksum_address.lower(),
            User.wallet_verified.is_(True),
            User.id != current_user.id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This MetaMask wallet address is already associated with another account.",
        )

    nonce = secrets.token_hex(16)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=WALLET_NONCE_TTL_MINUTES)
    message = (
        "TokenEstate Wallet Ownership Verification\n\n"
        f"User ID: {current_user.id}\n"
        f"Email: {current_user.email}\n"
        f"Wallet Address: {checksum_address}\n"
        f"Nonce: {nonce}\n"
        f"Issued At: {now.isoformat()}\n"
        f"Expires At: {expires_at.isoformat()}"
    )

    nonce_record = WalletNonce(
        user_id=current_user.id,
        wallet_address=checksum_address,
        nonce=nonce,
        message=message,
        expires_at=expires_at,
        used=False,
    )
    db.add(nonce_record)
    await db.commit()

    return WalletNonceResponse(nonce=nonce, message=message, expires_at=expires_at)


@auth_router.post("/wallet/verify", response_model=WalletVerifyResponse)
async def verify_wallet_ownership(
    body: WalletVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Verify MetaMask EIP-191 signature against stored nonce and associate wallet with user."""
    checksum_address = _normalize_eth_address(body.wallet_address)

    result = await db.execute(
        select(WalletNonce).where(
            WalletNonce.user_id == current_user.id,
            WalletNonce.nonce == body.nonce.strip(),
            func.lower(WalletNonce.wallet_address) == checksum_address.lower(),
        )
    )
    nonce_record = result.scalar_one_or_none()
    if not nonce_record or nonce_record.used:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already-used wallet verification nonce.",
        )

    now = datetime.now(timezone.utc)
    expires_at = nonce_record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now:
        nonce_record.used = True
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Wallet verification nonce has expired. Please request a new one.",
        )

    try:
        recovered = Account.recover_message(
            encode_defunct(text=nonce_record.message),
            signature=body.signature.strip(),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid wallet signature.",
        ) from exc

    if recovered.lower() != checksum_address.lower():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Signature does not match the provided wallet address.",
        )

    duplicate = await db.execute(
        select(User).where(
            func.lower(User.wallet_address) == checksum_address.lower(),
            User.wallet_verified.is_(True),
            User.id != current_user.id,
        )
    )
    if duplicate.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This MetaMask wallet address is already associated with another account.",
        )

    nonce_record.used = True
    current_user.wallet_address = checksum_address
    current_user.wallet_verified = True
    await db.commit()
    await db.refresh(current_user)

    new_token = create_access_token({
        "sub": current_user.email,
        "user_id": current_user.id,
        "role": current_user.role,
        "wallet_address": current_user.wallet_address,
    })

    return WalletVerifyResponse(
        access_token=new_token,
        token_type="bearer",
        user=current_user.to_response(),
    )


@auth_router.get("/roles", response_model=List[Dict[str, Any]])
def list_roles():
    """Returns list of available system roles with titles and descriptions."""
    return get_available_roles()


@user_router.get("", response_model=List[UserResponse])
async def list_all_users(
    admin: User = Depends(require_roles(Role.ADMIN, Role.REGISTRAR)),
    db: AsyncSession = Depends(get_db),
):
    """Admin/Registrar route: List all registered users in PostgreSQL."""
    result = await db.execute(select(User).order_by(User.id))
    users = result.scalars().all()
    return [u.to_response() for u in users]


@user_router.patch("/{user_id}/role", response_model=UserResponse)
async def set_role(
    user_id: int,
    body: RoleUpdate,
    admin: User = Depends(require_roles(Role.ADMIN, Role.REGISTRAR)),
    db: AsyncSession = Depends(get_db),
):
    """Admin/Registrar route: Modify target user's role in the database."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with ID {user_id} not found",
        )

    user.role = body.role.value if hasattr(body.role, "value") else str(body.role)
    await db.commit()
    await db.refresh(user)
    return user.to_response()
