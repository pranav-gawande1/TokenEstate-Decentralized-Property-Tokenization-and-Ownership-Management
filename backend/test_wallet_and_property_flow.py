import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authentication.models.models import User, WalletNonce
from authentication.router.router import auth_router
from authentication.services.dependencies import get_current_user
from database import get_db
from propertyRegistration.core.exceptions import (
    PropertyAlreadyExistsError,
    UnauthorizedRegistrationError,
    WalletNotVerifiedError,
)
from propertyRegistration.models.property import BlockchainStatus, Property, RegistrationStatus
from propertyRegistration.schemas.property import PropertyRegistrationRequest
from propertyRegistration.services.blockchain.mock_blockchain_service import MockBlockchainService
from propertyRegistration.services.property_service import PropertyService
from propertyRegistration.utils.wallet import DatabaseWalletVerificationService


class FakeResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class InMemoryAuthDB:
    def __init__(self, users: list[User]):
        self.users = users
        self.nonces: list[WalletNonce] = []
        self._next_nonce_id = 1

    def add(self, obj):
        if isinstance(obj, WalletNonce):
            obj.id = self._next_nonce_id
            self._next_nonce_id += 1
            self.nonces.append(obj)

    async def commit(self):
        return None

    async def refresh(self, obj):
        return None

    async def execute(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM wallet_nonces" in sql:
            user_id = params.get("user_id_1")
            nonce_val = params.get("nonce_1")
            addr_val = (params.get("lower_1") or "").lower()
            for n in self.nonces:
                if n.user_id == user_id and n.nonce == nonce_val and n.wallet_address.lower() == addr_val:
                    return FakeResult(n)
            return FakeResult(None)

        if "FROM users" in sql:
            addr_val = (params.get("lower_1") or "").lower()
            exclude_id = params.get("id_1")
            for u in self.users:
                if (
                    u.wallet_address.lower() == addr_val
                    and u.wallet_verified
                    and (exclude_id is None or u.id != exclude_id)
                ):
                    return FakeResult(u)
            return FakeResult(None)

        return FakeResult(None)


class FakePropertyRepository:
    def __init__(self):
        self.records: dict[str, Property] = {}

    async def create(self, record: Property):
        self.records[record.property_id] = record
        return record

    async def get_by_property_id(self, property_id: str):
        return self.records.get(property_id)

    async def exists(self, property_id: str) -> bool:
        return property_id in self.records

    async def get_by_id(self, record_id):
        for r in self.records.values():
            if r.id == record_id:
                return r
        return None


class TestWalletAndPropertyFlow(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.acct1 = Account.create()
        self.acct2 = Account.create()

    async def test_database_wallet_verifier_rejects_unverified_and_bad_signature(self):
        verifier = DatabaseWalletVerificationService()
        with self.assertRaises(WalletNotVerifiedError):
            await verifier.verify_wallet_ownership("1", self.acct1.address, wallet_verified=False)

        msg = "TokenEstate Property Registration Authorization"
        bad_sig = Account.sign_message(encode_defunct(text=msg), self.acct2.key).signature.hex()
        with self.assertRaises(WalletNotVerifiedError):
            await verifier.verify_wallet_ownership(
                "1", self.acct1.address, wallet_verified=True, signature=bad_sig, message=msg
            )

        good_sig = Account.sign_message(encode_defunct(text=msg), self.acct1.key).signature.hex()
        self.assertTrue(
            await verifier.verify_wallet_ownership(
                "1", self.acct1.address, wallet_verified=True, signature=good_sig, message=msg
            )
        )

    async def test_property_registration_and_reconciliation(self):
        db = AsyncMock()
        blockchain = MockBlockchainService(fail_registration=True)
        verifier = DatabaseWalletVerificationService()
        service = PropertyService(db, blockchain, verifier)
        service.repository = FakePropertyRepository()

        payload = PropertyRegistrationRequest(
            title="Greenwood Plot 42",
            survey_number="SY-402/1B",
            property_type="Residential",
            address="Plot 42, Koramangala",
            city="Bengaluru",
            district="Bengaluru Urban",
            state="Karnataka",
            pin_code="560034",
            area=Decimal("2400.50"),
            land_type="Freehold",
        )

        # Unauthenticated / no wallet -> rejected
        no_wallet_user = SimpleNamespace(user_id="1", wallet_address=None, wallet_verified=False, role="owner")
        with self.assertRaises(UnauthorizedRegistrationError):
            await service.register_property(no_wallet_user, payload)

        # Unverified wallet -> rejected
        unverified_user = SimpleNamespace(
            user_id="1", wallet_address=self.acct1.address, wallet_verified=False, role="owner"
        )
        with self.assertRaises(WalletNotVerifiedError):
            await service.register_property(unverified_user, payload)

        # Verified wallet, blockchain fails first -> marks RECONCILIATION_REQUIRED
        verified_user = SimpleNamespace(
            user_id="1", wallet_address=self.acct1.address, wallet_verified=True, role="owner"
        )
        msg = "Register SY-402/1B"
        sig = Account.sign_message(encode_defunct(text=msg), self.acct1.key).signature.hex()
        payload.signature_message = msg
        payload.wallet_signature = sig

        with self.assertRaises(Exception):
            await service.register_property(verified_user, payload)

        self.assertEqual(len(service.repository.records), 1)
        stored = next(iter(service.repository.records.values()))
        self.assertEqual(stored.registration_status, RegistrationStatus.RECONCILIATION_REQUIRED.value)

        # Retry succeeds without creating a duplicate row (Scenario 8)
        blockchain.fail_registration = False
        reconciled = await service.register_property(verified_user, payload)
        self.assertEqual(len(service.repository.records), 1)
        self.assertEqual(reconciled.registration_status, RegistrationStatus.REGISTERED.value)
        self.assertEqual(reconciled.blockchain_status, BlockchainStatus.CONFIRMED.value)
        self.assertIsNotNone(reconciled.transaction_hash)

        # Duplicate attempt after REGISTERED -> rejected
        with self.assertRaises(PropertyAlreadyExistsError):
            await service.register_property(verified_user, payload)

        # Officer approves the registered property -> VERIFIED
        officer_acct = Account.create()
        officer_user = SimpleNamespace(
            user_id="2", wallet_address=officer_acct.address, wallet_verified=True, role="officer"
        )
        approve_msg = f"Approve {reconciled.property_id}"
        approve_sig = Account.sign_message(encode_defunct(text=approve_msg), officer_acct.key).signature.hex()
        approved = await service.adjudicate_property(
            reconciled.id,
            officer_user,
            approve=True,
            note_or_reason="Verified against revenue records",
            wallet_signature=approve_sig,
            signature_message=approve_msg,
        )
        self.assertEqual(approved.registration_status, RegistrationStatus.VERIFIED.value)
        self.assertEqual(approved.reviewed_by_wallet, officer_acct.address)

        # Cannot reject an already finalized property
        with self.assertRaises(PropertyAlreadyExistsError):
            await service.adjudicate_property(
                reconciled.id,
                officer_user,
                approve=False,
                note_or_reason="Too late",
                wallet_signature=approve_sig,
                signature_message=approve_msg,
            )

        # Second property can be rejected by officer -> REJECTED
        payload2 = PropertyRegistrationRequest(
            title="Disputed Plot 99",
            survey_number="SY-999/Z",
            property_type="Residential",
            address="Plot 99, Indiranagar",
            city="Bengaluru",
            district="Bengaluru Urban",
            state="Karnataka",
            pin_code="560038",
            area=Decimal("1200.00"),
            land_type="Freehold",
        )
        reg2 = await service.register_property(verified_user, payload2)
        reject_msg = f"Reject {reg2.property_id}"
        reject_sig = Account.sign_message(encode_defunct(text=reject_msg), officer_acct.key).signature.hex()
        rejected = await service.adjudicate_property(
            reg2.id,
            officer_user,
            approve=False,
            note_or_reason="Boundary encroachment detected",
            wallet_signature=reject_sig,
            signature_message=reject_msg,
        )
        self.assertEqual(rejected.registration_status, RegistrationStatus.REJECTED.value)
        self.assertEqual(rejected.review_notes, "Boundary encroachment detected")

    def test_wallet_nonce_and_signature_verification_endpoints(self):
        user1 = User(
            id=1,
            username="owner1",
            email="owner1@example.com",
            hashed_password="x",
            full_name="Owner One",
            role="owner",
            wallet_address="",
            wallet_verified=False,
            is_active=True,
        )
        user2 = User(
            id=2,
            username="owner2",
            email="owner2@example.com",
            hashed_password="x",
            full_name="Owner Two",
            role="owner",
            wallet_address=self.acct2.address,
            wallet_verified=True,
            is_active=True,
        )
        fake_db = InMemoryAuthDB([user1, user2])

        app = FastAPI()
        app.include_router(auth_router, prefix="/api/v1")
        app.dependency_overrides[get_current_user] = lambda: user1
        app.dependency_overrides[get_db] = lambda: fake_db
        client = TestClient(app)

        # Duplicate wallet already verified by user2 -> 409 Conflict
        dup_res = client.post("/api/v1/auth/wallet/nonce", json={"wallet_address": self.acct2.address})
        self.assertEqual(dup_res.status_code, 409)

        # Valid nonce request for user1
        nonce_res = client.post("/api/v1/auth/wallet/nonce", json={"wallet_address": self.acct1.address})
        self.assertEqual(nonce_res.status_code, 200)
        nonce_data = nonce_res.json()

        # Invalid signature -> 401
        wrong_sig = Account.sign_message(
            encode_defunct(text=nonce_data["message"]), self.acct2.key
        ).signature.hex()
        bad_verify = client.post(
            "/api/v1/auth/wallet/verify",
            json={"wallet_address": self.acct1.address, "signature": wrong_sig, "nonce": nonce_data["nonce"]},
        )
        self.assertEqual(bad_verify.status_code, 401)

        # Valid signature -> 200 and associates wallet
        good_sig = Account.sign_message(
            encode_defunct(text=nonce_data["message"]), self.acct1.key
        ).signature.hex()
        ok_verify = client.post(
            "/api/v1/auth/wallet/verify",
            json={"wallet_address": self.acct1.address, "signature": good_sig, "nonce": nonce_data["nonce"]},
        )
        self.assertEqual(ok_verify.status_code, 200)
        body = ok_verify.json()
        self.assertTrue(body["user"]["wallet_verified"])
        self.assertEqual(body["user"]["wallet_address"], self.acct1.address)

        # Reusing used nonce -> 400
        replay = client.post(
            "/api/v1/auth/wallet/verify",
            json={"wallet_address": self.acct1.address, "signature": good_sig, "nonce": nonce_data["nonce"]},
        )
        self.assertEqual(replay.status_code, 400)


if __name__ == "__main__":
    unittest.main()
