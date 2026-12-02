from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from database import Base, engine, AsyncSessionLocal

from authentication.models.models import User, WalletNonce, seed_demo_users_if_needed  # noqa: F401
from propertyRegistration.models.property import Property  # noqa: F401

from documentVerification.routers.verification_router import (
    router as document_router,
)
from authentication.router.router import auth_router, user_router
from propertyRegistration.api.routers.properties import router as property_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                    "wallet_verified BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
            await conn.execute(
                text(
                    "UPDATE users SET wallet_verified = TRUE "
                    "WHERE wallet_address IS NOT NULL AND wallet_address <> '' AND wallet_verified = FALSE"
                )
            )
            await conn.execute(
                text(
                    "ALTER TABLE properties "
                    "ADD COLUMN IF NOT EXISTS reviewed_by_user_id VARCHAR(128), "
                    "ADD COLUMN IF NOT EXISTS reviewed_by_wallet VARCHAR(42), "
                    "ADD COLUMN IF NOT EXISTS review_notes TEXT, "
                    "ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ"
                )
            )

        async with AsyncSessionLocal() as session:
            await seed_demo_users_if_needed(session)

    except Exception as e:
        print(type(e).__name__)
        print(str(e))
        raise

    yield

    await engine.dispose()


app = FastAPI(
    title="TokenEstate Document Verification & Anti-Fraud Engine",
    version="1.0.0",
    description=(
        "3-Layer Document Forensics, Cryptographic Hashing, "
        "and IPFS Gateway for Polygon Real Estate."
    ),
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(document_router, prefix="/api/v1")

app.include_router(auth_router, prefix="/api/v1")

app.include_router(user_router, prefix="/api/v1")

app.include_router(property_router, prefix="/api/v1")


@app.get("/")
async def health_check():
    return {
        "status": "online",
        "network": "Polygon Amoy",
        "engine": "FastAPI + Web3",
    }