"""The hashes the app stores in place of a password and of the token of a user session."""

import hashlib
import hmac
import secrets

from aiwe.core.errors import InvalidOperationError


def hash_password(password: str) -> str:
    """The value of `users.password_hash` for a new password; InvalidOperationError for an empty one."""
    if not password:
        raise InvalidOperationError("the password is empty")
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def password_matches(password: str, password_hash: str) -> bool:
    """Whether *password* is the one *password_hash*, a value of `users.password_hash`, was made from."""
    salt, _, digest = password_hash.partition("$")
    return hmac.compare_digest(bytes.fromhex(digest), _scrypt(password, bytes.fromhex(salt)))


def token_hash(session_token: str) -> str:
    """The value of `user_sessions.token_hash` for the token in a browser's cookie."""
    return hashlib.sha256(session_token.encode()).hexdigest()


def _scrypt(password: str, salt: bytes) -> bytes:
    """The scrypt digest of *password* with *salt*. Changing a parameter makes every stored hash fail to verify."""
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
