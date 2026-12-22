---
name: crypto-attack
description: Crack hashes, attack JWT, RSA, and padding oracles
---

# Crypto attacks

## Hashes

- Identify by length (32 md5, 40 sha1, 64 sha256) or `hashid '<hash>'`.
- Fast: `hashcat -m 0 -a 0 h.txt rockyou.txt`, rules `-r best64.rule`.
- Slow (bcrypt/argon2): wordlist plus small rules only; check the cost.

## JWT

- `jwt_tool <jwt> -X a` for alg none; `-X k` for algorithm confusion when
  the app accepts its public key as an HMAC secret.
- Weak secret: `hashcat -m 16500 jwt.txt rockyou.txt`.
- Claim tampering: change `role`/`sub` and re-sign if the secret is known;
  else look for `kid` path traversal or SQLi in the key lookup.

## RSA

- Same modulus on two keys: gcd of the moduli gives the factors.
- Small e (3) with a short message: cube root.
- Close factors: Fermat. Small d: Wiener.
- `RsaCtfTool --publickey key.pub --uncipher cipher`.

## Padding oracle and ECB

- Oracle: flip bytes in the previous block; 200 vs 400 on padding is the
  oracle. Automate byte at a time.
- ECB: encrypt two identical 16-byte blocks; equal ciphertext blocks mean
  ECB, then cut and paste blocks.

## Output

The script, the recovered value, and the time it took.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
