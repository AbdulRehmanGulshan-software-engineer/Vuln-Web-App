"""Password hashing utilities.

INTENTIONALLY INSECURE — security education lab. Do not reuse.
"""

import hashlib


def hash_password(password: str) -> str:
    """Hash a password for storage.

    VULNERABILITY #5 (Weak Password Storage): MD5, no salt, no KDF.
    Identical passwords produce identical hashes and are trivially
    reversible with rainbow tables.
    """
    return hashlib.md5(password.encode("utf-8")).hexdigest()


def verify_password(plain: str, hashed: str) -> bool:
    """Check a plaintext password against a stored MD5 hexdigest.

    Uses plain string equality (not constant-time). Not used by login(),
    which compares hashes inside the SQL WHERE clause instead.
    """
    return hash_password(plain) == hashed
