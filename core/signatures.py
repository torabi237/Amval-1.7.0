"""Domain-separated Ed25519 envelopes; runtime only needs public keys."""
import base64
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def canonical(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sign_envelope(private_key, key_id, domain, payload):
    signature = private_key.sign(domain.encode("ascii") + b"\0" + canonical(payload))
    return {"payload": payload, "key_id": key_id, "signature": base64.b64encode(signature).decode("ascii")}


def verify_envelope(envelope, domain, public_keys):
    try:
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "key_id", "signature"}:
            raise ValueError("ساختار امضا معتبر نیست.")
        payload = envelope["payload"]
        if not isinstance(payload, dict):
            raise ValueError("محتوای امضا معتبر نیست.")
        public = base64.b64decode(public_keys[envelope["key_id"]], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public).verify(signature, domain.encode("ascii") + b"\0" + canonical(payload))
        return payload
    except (InvalidSignature, KeyError, TypeError, ValueError) as error:
        raise ValueError("امضای سمین افزار معتبر نیست یا کلید ناشناخته است.") from error
