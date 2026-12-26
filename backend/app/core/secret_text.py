"""Text that is stored encrypted, so a copy of the database doesn't give it away."""

import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.core.config import settings

# How everything Fernet writes starts
ENCRYPTED = "gAAAA"


def _fernet() -> Fernet:
    key = hashlib.sha256(f"stored-secrets:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


class SecretText(TypeDecorator):
    """
    Encrypted with a key made from SECRET_KEY. Changing that loses the stored values.
    Values saved before they were encrypted are read as they are.
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: Optional[str], dialect) -> Optional[str]:
        return None if value is None else _fernet().encrypt(value.encode()).decode()

    def process_result_value(self, value: Optional[str], dialect) -> Optional[str]:
        if value is None or not value.startswith(ENCRYPTED):
            return value
        try:
            return _fernet().decrypt(value.encode()).decode()
        except InvalidToken:
            return None
