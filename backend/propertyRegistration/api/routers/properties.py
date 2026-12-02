from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from propertyRegistration.api.dependencies import (
    AuthenticatedUser,
    get_current_user,
    get_property_service,
    require_property_roles,
)
from propertyRegistration.core.exceptions import (
    BlockchainTransactionError, BlockchainVerificationError, InvalidWalletError,
    PropertyAlreadyExistsError, PropertyNotFoundError, UnauthorizedRegistrationError, WalletNotVerifiedError,
)
from propertyRegistration.schemas.property import (
    BlockchainDetailsResponse,
    ConfirmTransactionRequest,
    PaginatedProperties,
    PropertyAdjudicationRequest,
    PropertyRegistrationRequest,
    PropertyResponse,
    VerificationResponse,
)
from propertyRegistration.services.property_service import PropertyService

router = APIRouter(prefix="/properties", tags=["Property Registration"])

@router.post("", response_model=PropertyResponse, status_code=201)
async def register_property(
    payload: PropertyRegistrationRequest,
    user: AuthenticatedUser = Depends(require_property_roles("admin", "owner")),
    service: PropertyService = Depends(get_property_service),
):
    try:
        return await service.register_property(user, payload)
    except (PropertyAlreadyExistsError, InvalidWalletError, WalletNotVerifiedError, UnauthorizedRegistrationError, BlockchainTransactionError) as exc:
        from fastapi import HTTPException
        status = 409 if isinstance(exc, PropertyAlreadyExistsError) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.get("", response_model=PaginatedProperties)
async def list_properties(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    mine: bool = Query(False, description="Filter only properties owned by current user"),
    status: str | None = Query(None, description="Filter by registration or blockchain status"),
    search: str | None = Query(None, description="Search term for title, survey_number, city"),
    user: AuthenticatedUser = Depends(get_current_user),
    service: PropertyService = Depends(get_property_service),
):
    items, total = await service.list_properties(
        user=user,
        page=page,
        page_size=page_size,
        mine=mine,
        status=status,
        search=search,
    )
    return PaginatedProperties(items=items, page=page, page_size=page_size, total=total)


@router.get("/{property_id}", response_model=PropertyResponse)
async def get_property(
    property_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: PropertyService = Depends(get_property_service),
):
    try:
        return await service.get_property(property_id, user)
    except PropertyNotFoundError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{property_id}/blockchain", response_model=BlockchainDetailsResponse)
async def get_blockchain_details(
    property_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    service: PropertyService = Depends(get_property_service),
):
    try:
        record, chain = await service.get_blockchain_details(property_id, user)
        return BlockchainDetailsResponse(
            property_id=record.property_id, blockchain_property_id=record.blockchain_property_id,
            owner=chain.owner, metadata_hash=chain.metadata_hash, transaction_hash=record.transaction_hash,
            block_number=record.block_number, contract_address=record.contract_address,
            chain_id=record.network_chain_id, registration_status=record.registration_status,
        )
    except PropertyNotFoundError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{property_id}/verify", response_model=VerificationResponse)
async def verify_property(
    property_id: UUID,
    user: AuthenticatedUser = Depends(require_property_roles("admin", "officer", "registrar")),
    service: PropertyService = Depends(get_property_service),
):
    try:
        database_hash, on_chain_hash, verified = await service.verify_property(property_id, user)
        return VerificationResponse(
            verified=verified, database_hash=database_hash, on_chain_hash=on_chain_hash,
            status="VERIFIED" if verified else "VERIFICATION_FAILED",
        )
    except PropertyNotFoundError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BlockchainVerificationError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=502, detail="Blockchain verification failed") from exc


@router.post("/{property_id}/confirm", response_model=PropertyResponse)
async def confirm_property_transaction(
    property_id: UUID,
    payload: ConfirmTransactionRequest,
    user: AuthenticatedUser = Depends(require_property_roles("admin", "owner")),
    service: PropertyService = Depends(get_property_service),
):
    try:
        return await service.confirm_transaction(property_id, payload.tx_hash, user)
    except PropertyNotFoundError as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (UnauthorizedRegistrationError, BlockchainTransactionError) as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{property_id}/approve", response_model=PropertyResponse)
async def approve_property(
    property_id: UUID,
    payload: PropertyAdjudicationRequest,
    user: AuthenticatedUser = Depends(require_property_roles("admin", "officer", "registrar")),
    service: PropertyService = Depends(get_property_service),
):
    from fastapi import HTTPException
    try:
        return await service.adjudicate_property(
            property_id,
            user,
            approve=True,
            note_or_reason=payload.notes,
            wallet_signature=payload.wallet_signature,
            signature_message=payload.signature_message,
        )
    except PropertyNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PropertyAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (UnauthorizedRegistrationError, WalletNotVerifiedError, InvalidWalletError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{property_id}/reject", response_model=PropertyResponse)
async def reject_property(
    property_id: UUID,
    payload: PropertyAdjudicationRequest,
    user: AuthenticatedUser = Depends(require_property_roles("admin", "officer", "registrar")),
    service: PropertyService = Depends(get_property_service),
):
    from fastapi import HTTPException
    try:
        return await service.adjudicate_property(
            property_id,
            user,
            approve=False,
            note_or_reason=payload.reason or payload.notes,
            wallet_signature=payload.wallet_signature,
            signature_message=payload.signature_message,
        )
    except PropertyNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PropertyAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (UnauthorizedRegistrationError, WalletNotVerifiedError, InvalidWalletError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
