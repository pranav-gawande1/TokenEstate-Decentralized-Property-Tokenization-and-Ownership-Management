import re

from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3

from propertyRegistration.core.exceptions import InvalidWalletError, WalletNotVerifiedError

_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")


def validate_wallet_address(address: str) -> str:
    if not address or not _ADDRESS_RE.fullmatch(address.strip()):
        raise InvalidWalletError("Invalid Ethereum-compatible wallet address")
    return Web3.to_checksum_address(address.strip())


class WalletVerificationService:
    """Wallet ownership verification interface."""

    async def verify_wallet_ownership(
        self,
        user_id: str,
        wallet_address: str,
        wallet_verified: bool = False,
        signature: str | None = None,
        message: str | None = None,
    ) -> bool:
        validate_wallet_address(wallet_address)
        return wallet_verified


class DatabaseWalletVerificationService(WalletVerificationService):
    """Verifies that the user's wallet was cryptographically verified in PostgreSQL,
    and optionally verifies a per-action EIP-191 MetaMask signature.
    """

    async def verify_wallet_ownership(
        self,
        user_id: str,
        wallet_address: str,
        wallet_verified: bool = False,
        signature: str | None = None,
        message: str | None = None,
    ) -> bool:
        checksum_addr = validate_wallet_address(wallet_address)
        if not wallet_verified:
            raise WalletNotVerifiedError(
                "MetaMask wallet is not verified. Please complete wallet verification first."
            )
        if signature and message:
            try:
                recovered = Account.recover_message(
                    encode_defunct(text=message),
                    signature=signature,
                )
            except Exception as exc:
                raise WalletNotVerifiedError("Invalid MetaMask transaction signature") from exc
            if recovered.lower() != checksum_addr.lower():
                raise WalletNotVerifiedError(
                    "MetaMask signature does not match the user's verified wallet address"
                )
        return True


class DemoWalletVerificationService(WalletVerificationService):
    """Development-only verifier for isolated unit tests."""

    async def verify_wallet_ownership(
        self,
        user_id: str,
        wallet_address: str,
        wallet_verified: bool = True,
        signature: str | None = None,
        message: str | None = None,
    ) -> bool:
        validate_wallet_address(wallet_address)
        return True