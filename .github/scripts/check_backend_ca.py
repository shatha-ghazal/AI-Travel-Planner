"""Verify that the backend image's bundled OpenSSL loads its default CA file."""

import ctypes
import os
from pathlib import Path

import psycopg
from psycopg_binary import pq


def main() -> None:
    if psycopg.pq.__impl__ != "binary":
        raise SystemExit("Expected psycopg's binary implementation")
    bundle = Path("/etc/ssl/certs/ca-certificates.crt")
    if os.geteuid() == 0 or os.environ.get("SSL_CERT_FILE") != str(bundle):
        raise SystemExit("Expected a non-root image process with the Debian CA path")
    if not os.access(bundle, os.R_OK) or not bundle.stat().st_size:
        raise SystemExit("Debian CA bundle is unreadable or empty")

    # Resolve the symbols from psycopg's extension, which links its own OpenSSL.
    openssl = ctypes.CDLL(pq.__file__)
    openssl.TLS_client_method.restype = ctypes.c_void_p
    openssl.SSL_CTX_new.argtypes = [ctypes.c_void_p]
    openssl.SSL_CTX_new.restype = ctypes.c_void_p
    openssl.SSL_CTX_free.argtypes = [ctypes.c_void_p]
    openssl.SSL_CTX_free.restype = None
    openssl.SSL_CTX_set_default_verify_file.argtypes = [ctypes.c_void_p]
    openssl.SSL_CTX_set_default_verify_file.restype = ctypes.c_int

    context = openssl.SSL_CTX_new(openssl.TLS_client_method())
    if not context:
        raise SystemExit("Could not create a bundled OpenSSL client context")
    try:
        if openssl.SSL_CTX_set_default_verify_file(context) != 1:
            raise SystemExit("Bundled OpenSSL could not load the default CA file")
    finally:
        openssl.SSL_CTX_free(context)
    print("Backend image CA trust check passed")


if __name__ == "__main__":
    main()
