import os
import re


JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")

if not re.fullmatch(r"[0-9a-f]{64}", JWT_SECRET_KEY):
    raise ValueError(
        "JWT_SECRET_KEY must contain exactly 64 lowercase hexadecimal characters"
    )


JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60
