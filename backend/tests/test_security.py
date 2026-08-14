"""Unit tests for security primitives: crypto, passwords, JWT, path jail."""

from __future__ import annotations

import pytest

from app.security.crypto import SecretCipher, _derive_dev_key
from app.security.jwt import TokenError, create_access_token, decode_access_token
from app.security.passwords import hash_password, verify_password
from app.security.paths import (
    PathEscapeError,
    relative_to_workdir,
    resolve_in_workdir,
)


# --- crypto ---
def test_cipher_round_trip():
    cipher = SecretCipher(_derive_dev_key("seed"))
    secret = "sk-super-secret-token-123"
    token = cipher.encrypt(secret)
    assert token != secret
    assert cipher.decrypt(token) == secret


def test_cipher_wrong_key_fails():
    a = SecretCipher(_derive_dev_key("seed-a"))
    b = SecretCipher(_derive_dev_key("seed-b"))
    token = a.encrypt("hello")
    with pytest.raises(ValueError):
        b.decrypt(token)


def test_cipher_ciphertext_differs_each_time():
    cipher = SecretCipher(_derive_dev_key("seed"))
    assert cipher.encrypt("x") != cipher.encrypt("x")  # Fernet uses random IV


# --- passwords ---
def test_password_hash_and_verify():
    h = hash_password("correct horse battery staple")
    assert h != "correct horse battery staple"
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)


def test_password_long_input_supported():
    long_pw = "a" * 500  # exceeds bcrypt's 72-byte limit; pre-hash handles it
    h = hash_password(long_pw)
    assert verify_password(long_pw, h)
    assert not verify_password("a" * 499, h)


def test_verify_bad_hash_returns_false():
    assert not verify_password("x", "not-a-real-hash")


# --- jwt ---
def test_jwt_round_trip():
    token = create_access_token("user-123")
    assert decode_access_token(token) == "user-123"


def test_jwt_expired():
    token = create_access_token("user-123", expires_minutes=-1)
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_jwt_tampered():
    token = create_access_token("user-123")
    with pytest.raises(TokenError):
        decode_access_token(token + "tamper")


# --- path jail ---
@pytest.mark.parametrize(
    "user_path,expected",
    [
        ("src/main.py", "/home/user/repo/src/main.py"),
        ("./a/b.txt", "/home/user/repo/a/b.txt"),
        ("a/../b.txt", "/home/user/repo/b.txt"),
        ("", None),
    ],
)
def test_resolve_in_workdir_ok(user_path, expected):
    wd = "/home/user/repo"
    if expected is None:
        with pytest.raises(PathEscapeError):
            resolve_in_workdir(wd, user_path)
    else:
        assert resolve_in_workdir(wd, user_path) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "../etc/passwd",
        "../../../../etc/shadow",
        "/etc/passwd",
        "src/../../outside.txt",
        "a/b/../../../c.txt",
    ],
)
def test_resolve_in_workdir_escape(bad):
    with pytest.raises(PathEscapeError):
        resolve_in_workdir("/home/user/repo", bad)


def test_relative_to_workdir():
    assert relative_to_workdir("/home/user/repo", "src/a.py") == "src/a.py"
    assert relative_to_workdir("/home/user/repo", ".") == "."
