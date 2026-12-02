from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from authentication.models.models import User
from authentication.services.jwt_handler import decode_access_token
from database import get_db
from propertyRegistration.core.config import get_settings
from propertyRegistration.services.blockchain.mock_blockchain_service import MockBlockchainService
from propertyRegistration.services.blockchain.polygon_service import PolygonBlockchainService
from propertyRegistration.services.property_service import PropertyService
from propertyRegistration.utils.wallet import (
    DatabaseWalletVerificationService,
    WalletVerificationService,
)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    wallet_address: str | None
    wallet_verified: bool
    role: str


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AuthenticatedUser:
    """Extracts authenticated user from Bearer JWT and loads their verified
    wallet state from PostgreSQL. Never trusts client-supplied wallet headers.
    """
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = auth_header.split(" ", 1)[1].strip()
    payload = decode_access_token(token)
    if not payload or payload.get("user_id") is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await db.execute(select(User).where(User.id == payload["user_id"]))
    db_user = result.scalar_one_or_none()
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Authenticated user account no longer exists.",
        )
    if not db_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated.",
        )

    return AuthenticatedUser(
        user_id=str(db_user.id),
        wallet_address=db_user.wallet_address or None,
        wallet_verified=bool(db_user.wallet_verified),
        role=(db_user.role or "").lower(),
    )


def require_property_roles(*allowed_roles: str):
    """Dependency enforcing role permissions on property and verification endpoints."""
    allowed_set = {r.lower() for r in allowed_roles}

    async def checker(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        user_role = (user.role or "").lower()
        if user_role not in allowed_set and "admin" not in user_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied. Action restricted. Your role '{user.role}' is not authorized.",
            )
        return user

    return checker


def get_wallet_verifier() -> WalletVerificationService:
    return DatabaseWalletVerificationService()


def get_blockchain_service():
    settings = get_settings()
    if settings.blockchain_service == "polygon":
        return PolygonBlockchainService(settings)
    return MockBlockchainService()


def get_property_service(
    db=Depends(get_db),
    blockchain=Depends(get_blockchain_service),
    wallet_verifier=Depends(get_wallet_verifier),
) -> PropertyService:
    return PropertyService(db, blockchain, wallet_verifier)