---
name: crypto-implement
description: Implement AES/SHA/HMAC/RSA from spec, constant time
---

# Crypto implementation

## Rules

- Never roll a primitive for production; for learning or fixing a
  broken import, follow the spec vector by vector.
- Test against the official vectors (NIST CAVP): AES-CBC/GCM, SHA-256,
  HMAC (RFC 4231), RSA (RFC 8017), Ed25519 (RFC 8032).
- Constant time: no secret-dependent branches or table indexes;
  `hmac.compare_digest` / `CRYPTO_memcmp`; XOR + bit tricks for select.

## Primitives, where the traps are

- AES: S-box table = cache timing risk (use AES-NI or bitslicing);
  GCM: unique nonce per key mandatory, 96-bit IV, tag 16 bytes;
  CBC: padding oracle if errors leak -- always MAC-then-encrypt or
  AEAD; padding check must be constant time.
- SHA-256: Merkle-Damgard -- length extension is real; length
  extension attack works when `H(secret || msg)` is used as a MAC
  (use HMAC instead).
- HMAC: `H((K xor opad) || H((K xor ipad) || m))`; key > block size
  gets hashed first.
- RSA: PKCS#1 v1.5 verify is where Bleichenbacher lives (padding check
  strict, no error oracle); use OAEP for encryption, PSS for signatures.
- ECDSA nonce reuse leaks the private key: `k` recovered from two
  signatures with the same `r` (`k = (z1-z2)/(s1-s2)`).

## Output

Implementation plus the vector table: every test passes, timing
constant (rough bench).

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
