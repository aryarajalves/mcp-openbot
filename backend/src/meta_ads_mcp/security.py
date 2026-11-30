"""Utilitários de segurança: Argon2id, rate limit de login, JWT e criptografia de tokens."""

from __future__ import annotations

import base64
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import math
import threading
import time
from typing import Any

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
import jwt

_ARGON2_HASHER = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    """Gera hash Argon2id seguro para senhas de usuário."""
    if not password:
        raise ValueError("Senha não pode ser vazia.")
    return _ARGON2_HASHER.hash(password)


def _verify_legacy_pbkdf2(password: str, stored_hash: str) -> bool:
    """Verifica hashes legados no formato pbkdf2_sha256$<iter>$<salt>$<digest>."""
    try:
        scheme, iter_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica senha contra Argon2id ou hash legado PBKDF2 em tempo constante."""
    if not password or not stored_hash:
        return False
    if stored_hash.startswith("$argon2"):
        try:
            return _ARGON2_HASHER.verify(stored_hash, password)
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            return False
    if stored_hash.startswith("pbkdf2_sha256$"):
        return _verify_legacy_pbkdf2(password, stored_hash)
    return False


def needs_password_rehash(stored_hash: str) -> bool:
    """Indica se o hash armazenado deve ser atualizado para os parâmetros Argon2id atuais."""
    if stored_hash.startswith("pbkdf2_sha256$"):
        return True
    try:
        return _ARGON2_HASHER.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


class LoginRateLimiter:
    """Limitador em janela deslizante por IP para proteger a rota de login."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 900,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts deve ser >= 1.")
        if window_seconds < 1:
            raise ValueError("window_seconds deve ser >= 1.")
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._failures.get(key)
        if bucket is None:
            bucket = deque()
            self._failures[key] = bucket
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def check(self, client_key: str) -> int | None:
        """Retorna segundos restantes de bloqueio ou None se o cliente puder tentar."""
        now = self._clock()
        with self._lock:
            bucket = self._prune(client_key, now)
            if not bucket:
                self._failures.pop(client_key, None)
                return None
            if len(bucket) < self.max_attempts:
                return None
            remaining = math.ceil((bucket[0] + self.window_seconds) - now)
            return max(1, remaining)

    def record_failure(self, client_key: str) -> None:
        """Registra uma tentativa de login falha para o IP informado."""
        now = self._clock()
        with self._lock:
            bucket = self._prune(client_key, now)
            bucket.append(now)

    def reset(self, client_key: str) -> None:
        """Limpa o histórico de falhas após login bem-sucedido."""
        with self._lock:
            self._failures.pop(client_key, None)


class SlidingWindowRateLimiter:
    """Limitador geral de requisições em janela deslizante por IP."""

    def __init__(
        self,
        max_requests: int = 60,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests deve ser >= 1.")
        if window_seconds < 1:
            raise ValueError("window_seconds deve ser >= 1.")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, client_key: str) -> int | None:
        """Registra uma requisição e retorna segundos de espera se exceder o limite."""
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.get(client_key)
            if bucket is None:
                bucket = deque()
                self._hits[client_key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                remaining = math.ceil((bucket[0] + self.window_seconds) - now)
                return max(1, remaining)
            bucket.append(now)
            return None


def extract_client_ip_from_scope(scope: Any) -> str:
    """Extrai o IP do cliente a partir do escopo ASGI (considerando proxies reversos)."""
    headers_map: dict[bytes, bytes] = {}
    for name, value in scope.get("headers", ()):
        headers_map[name.lower()] = value

    forwarded = headers_map.get(b"x-forwarded-for", b"").decode("latin-1")
    if forwarded:
        first_ip = forwarded.split(",", 1)[0].strip()
        if first_ip:
            return first_ip

    real_ip = headers_map.get(b"x-real-ip", b"").decode("latin-1").strip()
    if real_ip:
        return real_ip

    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client and client[0]:
        return str(client[0])
    return "unknown"


class TokenCipher:
    """Criptografia simétrica (Fernet) para tokens da Meta armazenados no PostgreSQL."""

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError("Chave de criptografia não pode ser vazia.")
        derived_key = base64.urlsafe_b64encode(
            hashlib.sha256(secret.encode("utf-8")).digest()
        )
        self._fernet = Fernet(derived_key)

    def encrypt(self, plaintext: str) -> str:
        """Criptografa um token em texto claro."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        """Descriptografa um token armazenado."""
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Falha ao descriptografar token armazenado.") from exc


def mask_token(token: str) -> str:
    """Mascara um token para exibição segura na interface administrativa."""
    cleaned = token.strip()
    if len(cleaned) <= 10:
        return "***"
    return f"{cleaned[:6]}...{cleaned[-4:]}"


def create_access_token(
    user_id: int,
    email: str,
    role: str,
    secret: str,
    expires_hours: int = 24,
) -> str:
    """Gera um token JWT HS256 para autenticação do painel administrativo."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=expires_hours)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(token: str, secret: str) -> dict[str, Any]:
    """Valida e decodifica um JWT HS256."""
    return jwt.decode(token, secret, algorithms=["HS256"])
