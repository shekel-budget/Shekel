"""
Shekel Budget App -- The key algorithms a passkey may be made by, and the key as it is kept.

The registration options offer :data:`OFFERED_ALGORITHMS`, and fido2 refuses a
new key of any other.  Those are the algorithms of :data:`_KEY_TYPE_OF`, the
map :func:`kept_key` trims a key by, so every algorithm offered is one whose
key Shekel can keep: the two are one list (CLAUDE.md rule 14).

Its own module because the ceremony server (:func:`._ceremony.server`) reads
what is offered and the add (:mod:`._adding`) trims what the device made.
"""

from cryptography.exceptions import InvalidSignature
from fido2 import cbor
from fido2.cose import CoseKey

from app.services.passkey_service._refusals import PasskeyRefusal, PasskeyRefused
from app.services.passkey_service._responses import UNREADABLE

# A COSE key's two members every key type has (RFC 9052, section 7.1).
_KEY_TYPE = 1
_ALGORITHM = 3

# The COSE key types (IANA's COSE Key Types registry).
_OKP = 1
_EC2 = 2
_RSA = 3
_AKP = 7

#: The key type of each algorithm the registration options offer, by IANA's
#: COSE Algorithms registry, the one preferred first: the ten algorithms and
#: the order of fido2 2.3's own default
#: (``fido2.server.DEFAULT_ALLOWED_ALGORITHMS``), spelled here so an algorithm
#: a later fido2 adds is offered only once this map says what its key holds.
_KEY_TYPE_OF = {
    -7: _EC2,     # ES256
    -8: _OKP,     # EdDSA (Ed25519)
    -35: _EC2,    # ES384
    -36: _EC2,    # ES512
    -37: _RSA,    # PS256
    -257: _RSA,   # RS256
    -47: _EC2,    # ES256K
    -48: _AKP,    # ML-DSA-44
    -49: _AKP,    # ML-DSA-65
    -50: _AKP,    # ML-DSA-87
}

#: The algorithms the registration options offer, in order of preference.
OFFERED_ALGORITHMS = tuple(_KEY_TYPE_OF)

#: The labels of each key type's public members: what a sign-in verifies a
#: signature by (RFC 9053, 7.1 and 7.2; RFC 8230, 4; and the ML-DSA draft's
#: AKP type, draft-ietf-cose-dilithium).  A private member, a key id and
#: anything else an authenticator adds is none of these, and is dropped.
_PUBLIC_MEMBERS = {
    _OKP: (-1, -2),       # crv, x
    _EC2: (-1, -2, -3),   # crv, x, y
    _RSA: (-1, -2),       # n, e
    _AKP: (-1,),          # pub
}


def kept_key(public_key: CoseKey) -> bytes:
    """Return the new passkey's key as held and kept, refusing one no sign-in could verify by.

    Its key type must be its algorithm's.  The key is then trimmed
    (ruling#3543): re-encoded with its key type, its algorithm and that type's
    public members alone (:data:`_PUBLIC_MEMBERS`), so what is held and kept
    is what a sign-in verifies by and no more.  The trimmed key must load:
    asked to verify an empty signature over an empty message, a key that loads
    refuses the signature (``InvalidSignature``), and a malformed one raises
    while it is built, a member missing among them.  Loading is all this
    proves; that the key verifies is proven by the add's sign-in
    (ruling#3525), which is checked against this trimmed key, and which this
    check keeps a key that cannot load from reaching: fido2 would raise on one
    there as no refusal at all.

    Args:
        public_key: The key the authenticator made, as fido2 read it, its
            algorithm one of :data:`OFFERED_ALGORITHMS`: fido2's
            ``register_complete`` has refused any other.

    Returns:
        The trimmed key, CBOR-encoded as the tables keep it.

    Raises:
        PasskeyRefused: ``UNUSABLE_KEY``.
    """
    algorithm = public_key[_ALGORITHM]
    key_type = _KEY_TYPE_OF[algorithm]
    if public_key.get(_KEY_TYPE) != key_type:
        raise PasskeyRefused(PasskeyRefusal.UNUSABLE_KEY)
    try:
        trimmed = CoseKey.parse(
            {_KEY_TYPE: key_type, _ALGORITHM: algorithm}
            | {label: public_key[label] for label in _PUBLIC_MEMBERS[key_type]}
        )
        trimmed.verify(b"", b"")
    except InvalidSignature:
        return cbor.encode(trimmed)
    except UNREADABLE as error:
        raise PasskeyRefused(PasskeyRefusal.UNUSABLE_KEY) from error
    raise PasskeyRefused(PasskeyRefusal.UNUSABLE_KEY)
