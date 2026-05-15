"""RSA verification de tokens de licenca.

Servidor assina token com chave PRIVADA. Cliente valida com chave PUBLICA
embedded. Se cracker tentar gerar token falso, precisaria da chave privada
(que nunca sai do servidor).

Token format (JSON):
    {
        "user_id": "abc123",
        "hardware_hash": "sha256...",
        "issued_at": 1234567890,
        "expires_at": 1234567890,
        "tier": "pro",
        "signature": "base64..."
    }

Signature = RSA_sign(SHA256(json sem campo signature), private_key)
Verification = RSA_verify(payload, signature, public_key)

Requer: pip install cryptography
"""
import json
import base64
import hashlib
import time
from pathlib import Path


class TokenInvalid(Exception):
    pass


class TokenExpired(Exception):
    pass


class HardwareMismatch(Exception):
    pass


def _load_public_key(pub_key_path):
    """Carrega chave publica RSA de arquivo .pem."""
    from cryptography.hazmat.primitives import serialization
    with open(pub_key_path, 'rb') as f:
        return serialization.load_pem_public_key(f.read())


def verify_token(token_str, expected_hardware_hash, pub_key_path):
    """Valida token: assinatura RSA + hardware hash + expiry.

    Args:
        token_str: JSON do token (str)
        expected_hardware_hash: fingerprint do PC atual
        pub_key_path: caminho pra public_key.pem

    Returns:
        dict do token validado (sem campo signature)

    Raises:
        TokenInvalid: assinatura nao bate, formato errado, etc.
        TokenExpired: data passou
        HardwareMismatch: hash nao bate com o PC
    """
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.exceptions import InvalidSignature

    try:
        token = json.loads(token_str)
    except (json.JSONDecodeError, TypeError):
        raise TokenInvalid("Token nao e JSON valido")

    if not isinstance(token, dict):
        raise TokenInvalid("Token raiz nao e objeto")

    sig_b64 = token.pop('signature', None)
    if not sig_b64:
        raise TokenInvalid("Token sem signature")

    # Reconstroi payload na MESMA ordem usada na assinatura (sort_keys)
    payload_bytes = json.dumps(
        token, sort_keys=True, separators=(',', ':')).encode('utf-8')
    try:
        signature = base64.b64decode(sig_b64)
    except Exception:
        raise TokenInvalid("Signature nao e base64 valido")

    pub_key = _load_public_key(pub_key_path)
    try:
        pub_key.verify(
            signature, payload_bytes,
            padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise TokenInvalid("Assinatura RSA invalida")

    # Hardware check
    expected_hw = token.get('hardware_hash')
    if expected_hw != expected_hardware_hash:
        raise HardwareMismatch(
            f"Token vinculado a outro PC (esperado={expected_hw[:8] if expected_hw else 'NONE'}.., atual={expected_hardware_hash[:8]}..)")

    # Expiry check
    now = int(time.time())
    expires = token.get('expires_at', 0)
    if expires > 0 and now > expires:
        raise TokenExpired(
            f"Licenca expirou em {time.strftime('%Y-%m-%d', time.gmtime(expires))}")

    return token


def sign_token(payload, priv_key_path):
    """SO PRO SERVER: assina payload com chave privada. Retorna token JSON.

    Cliente NUNCA deve ter acesso a chave privada. Esta funcao existe
    aqui pra reuso pelo server (mesmo modulo crypto).
    """
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    with open(priv_key_path, 'rb') as f:
        priv_key = serialization.load_pem_private_key(f.read(), password=None)

    payload_clean = {k: v for k, v in payload.items() if k != 'signature'}
    payload_bytes = json.dumps(
        payload_clean, sort_keys=True, separators=(',', ':')).encode('utf-8')

    signature = priv_key.sign(
        payload_bytes, padding.PKCS1v15(), hashes.SHA256())

    out = dict(payload_clean)
    out['signature'] = base64.b64encode(signature).decode('utf-8')
    return json.dumps(out)


def generate_keypair(priv_path, pub_path, key_size=2048):
    """SO PRO SETUP INICIAL: gera par RSA, salva em arquivos.
    Roda 1x na vida do server. Public key embedded no client."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    priv = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    pub = priv.public_key()

    with open(priv_path, 'wb') as f:
        f.write(priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()))

    with open(pub_path, 'wb') as f:
        f.write(pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo))


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'genkey':
        Path('private_key.pem').parent.mkdir(parents=True, exist_ok=True)
        generate_keypair('private_key.pem', 'public_key.pem')
        print("Gerado: private_key.pem (SECRETO) e public_key.pem (embedded no client)")
    else:
        print("Uso: python crypto.py genkey")
