"""
signer.py - Pure-Python APK tooling: zip writing with alignment, key
generation, JAR (v1) signing and APK Signature Scheme v2 signing.
"""
import io
import struct
import zlib
import hashlib
import datetime

from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes, serialization
from cryptography import x509
from cryptography.x509.oid import NameOID


# --------------------------------------------------------------------------
# Zip writer with 4-byte data alignment
# --------------------------------------------------------------------------
class ZipEntry:
    def __init__(self, name, data, compress=True):
        self.name = name if isinstance(name, bytes) else name.encode('utf-8')
        self.data = data
        self.compress = compress


def build_zip(entries):
    """Create a zip archive with all entry data 4-byte aligned."""
    out = io.BytesIO()
    central = []
    for e in entries:
        crc = zlib.crc32(e.data) & 0xFFFFFFFF
        if e.compress and len(e.data) > 0:
            c = zlib.compressobj(9, zlib.DEFLATED, -15)
            payload = c.compress(e.data) + c.flush()
            method = 8
            if len(payload) >= len(e.data):
                payload, method = e.data, 0
        else:
            payload, method = e.data, 0

        offset = out.tell()
        base = offset + 30 + len(e.name)
        need = (4 - (base % 4)) % 4
        extra = b''
        if need:
            # padding extra field: id 0x0000, size `need`, then `need` zero bytes
            # (total extra length 4+need keeps data 4-byte aligned)
            extra = struct.pack('<HH', 0x0000, need) + b'\x00' * need

        out.write(struct.pack('<IHHHHHIIIHH',
                              0x04034b50, 20, 0, method, 0, 0,
                              crc, len(payload), len(e.data),
                              len(e.name), len(extra)))
        out.write(e.name)
        out.write(extra)
        out.write(payload)
        central.append((e.name, crc, len(payload), len(e.data), method,
                        offset, len(extra)))

    cd_offset = out.tell()
    for (name, crc, csize, usize, method, offset, _extra_len) in central:
        out.write(struct.pack('<IHHHHHHIIIHHHHHII',
                              0x02014b50, 20, 20, 0, method, 0, 0,
                              crc, csize, usize,
                              len(name), 0, 0, 0, 0, 0, offset))
        out.write(name)
    cd_size = out.tell() - cd_offset
    out.write(struct.pack('<IHHHHIIH',
                          0x06054b50, 0, 0,
                          len(central), len(central),
                          cd_size, cd_offset, 0))
    return out.getvalue()


# --------------------------------------------------------------------------
# Keys / certificate
# --------------------------------------------------------------------------
def generate_key_and_cert(key_path, cert_path, cn="Comic Reader"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    with open(key_path, 'wb') as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
    with open(cert_path, 'wb') as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def load_key_and_cert(key_path, cert_path):
    key = serialization.load_pem_private_key(open(key_path, 'rb').read(), password=None)
    cert = x509.load_pem_x509_certificate(open(cert_path, 'rb').read())
    return key, cert


# --------------------------------------------------------------------------
# v1 (JAR) signing
# --------------------------------------------------------------------------
def _b64(data):
    import base64
    return base64.b64encode(data).decode('ascii')


def _manifest_section(name, digest):
    return f"Name: {name}\r\nSHA-256-Digest: {digest}\r\n\r\n"


def sign_v1(entries, key, cert):
    """Return (manifest_bytes, sf_bytes, cert_rsa_bytes)."""
    lines = ["Manifest-Version: 1.0\r\n", "Created-By: Comic Reader Builder\r\n", "\r\n"]
    sections = {}
    for e in entries:
        if e.name.startswith(b'META-INF/'):
            continue
        name = e.name.decode('utf-8')
        dig = _b64(hashlib.sha256(e.data).digest())
        sec = _manifest_section(name, dig)
        sections[name] = sec
        lines.append(sec)
    manifest = ''.join(lines).encode('utf-8')

    sf_lines = ["Signature-Version: 1.0\r\n",
                "Created-By: Comic Reader Builder\r\n",
                f"SHA-256-Digest-Manifest: {_b64(hashlib.sha256(manifest).digest())}\r\n",
                "\r\n"]
    for name, sec in sections.items():
        sf_lines.append(f"Name: {name}\r\n")
        sf_lines.append(f"SHA-256-Digest: {_b64(hashlib.sha256(sec.encode()).digest())}\r\n")
        sf_lines.append("\r\n")
    sf = ''.join(sf_lines).encode('utf-8')

    # PKCS#7 SignedData (detached), classic jarsigner layout
    rsa_sig = key.sign(sf, padding.PKCS1v15(), hashes.SHA256())
    p7 = _pkcs7_signed_data(sf, rsa_sig, cert)
    return manifest, sf, p7


# --- minimal DER helpers ---
def der_len(n):
    if n < 0x80:
        return bytes([n])
    out = []
    while n:
        out.append(n & 0xFF)
        n >>= 8
    out.reverse()
    return bytes([0x80 | len(out)]) + bytes(out)


def tlv(tag, content):
    return bytes([tag]) + der_len(len(content)) + content


def seq(*items):
    return tlv(0x30, b''.join(items))


def setof(*items):
    return tlv(0x31, b''.join(items))


def der_int(v):
    if isinstance(v, int):
        b = v.to_bytes((v.bit_length() + 7) // 8 or 1, 'big')
        if b[0] & 0x80:
            b = b'\x00' + b
    else:
        b = v
    return tlv(0x02, b)


def oid(s):
    parts = [int(x) for x in s.split('.')]
    out = bytes([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        stack = [p & 0x7F]
        p >>= 7
        while p:
            stack.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(stack))
    return tlv(0x06, out)


def octet(data):
    return tlv(0x04, data)


def null():
    return b'\x05\x00'


SHA256_OID = '2.16.840.1.101.3.4.2.1'
RSA_OID = '1.2.840.113549.1.1.1'
SIGNEDDATA_OID = '1.2.840.113549.1.7.2'
DATA_OID = '1.2.840.113549.1.7.1'


def _pkcs7_signed_data(sf_bytes, rsa_sig, cert):
    """Build PKCS#7 ContentInfo/SignedData DER (detached, no signed attrs)."""
    digest_algs = setof(seq(oid(SHA256_OID), null()))
    content_info = seq(oid(DATA_OID))  # detached: no content
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    certificates = tlv(0xA0, cert_der)
    serial = cert.serial_number.to_bytes((cert.serial_number.bit_length() + 7) // 8, 'big')
    if serial[0] & 0x80:
        serial = b'\x00' + serial
    issuer_and_serial = seq(cert.issuer.public_bytes(), der_int(serial))
    signer_info = seq(
        der_int(1),
        issuer_and_serial,
        seq(oid(SHA256_OID), null()),
        seq(oid(RSA_OID), null()),
        octet(rsa_sig),
    )
    signed_data = seq(
        der_int(1),
        digest_algs,
        content_info,
        certificates,
        setof(signer_info),
    )
    return seq(oid(SIGNEDDATA_OID), tlv(0xA0, signed_data))


# --------------------------------------------------------------------------
# v2 signing
# --------------------------------------------------------------------------
APK_SIG_BLOCK_MAGIC = b'APK Sig Block 42'
V2_SIG_ID = 0x7109871a
SIG_ALG_RSA_SHA256 = 0x0103


def _chunked_digest(data):
    CHUNK = 1024 * 1024
    h = hashlib.sha256()
    off = 0
    if len(data) == 0:
        h.update(b'\xa5')
        h.update(struct.pack('<I', 0))
        return h.digest()
    while off < len(data):
        chunk = data[off:off + CHUNK]
        h.update(b'\xa5')
        h.update(struct.pack('<I', len(chunk)))
        h.update(chunk)
        off += len(chunk)
    return h.digest()


def _len_pref(data):
    return struct.pack('<I', len(data)) + data


def sign_v2(apk_bytes, key, cert):
    """Return apk_bytes with an APK Signing Block (v2) inserted.

    Layout (per APK Signature Scheme v2):
      id-value = u32 signers_len
                 u32 signer_len
                 u32 signed_data_len, signed_data
                 u32 signatures_len, signatures
                 u32 public_key_len, public_key
      signed_data = u32 digests_len, digests, u32 certs_len, certs, u32 attrs_len, attrs
      digests entry = u32 entry_len, u32 sig_alg, u32 digest_len, digest
      signatures entry = u32 entry_len, u32 sig_alg, u32 sig_len, signature
    """
    eocd_off = apk_bytes.rfind(b'PK\x05\x06')
    assert eocd_off > 0
    cd_offset = struct.unpack('<I', apk_bytes[eocd_off + 16:eocd_off + 20])[0]

    cert_der = cert.public_bytes(serialization.Encoding.DER)
    pub_der = cert.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo)

    def make_value(digest):
        dig_entry = _len_pref(struct.pack('<I', SIG_ALG_RSA_SHA256) + _len_pref(digest))
        digests_field = _len_pref(dig_entry)
        certs_field = _len_pref(_len_pref(cert_der))
        attrs_field = _len_pref(b'')
        signed_data = digests_field + certs_field + attrs_field
        return signed_data, pub_der

    # first pass with placeholder digest to learn the block size
    signed_data, pub_der = make_value(b'\x00' * 32)
    sig_entry = _len_pref(struct.pack('<I', SIG_ALG_RSA_SHA256) + _len_pref(b'\x00' * 256))
    signatures_field = _len_pref(sig_entry)
    signer_content = (_len_pref(signed_data) + signatures_field +
                      _len_pref(pub_der))
    value = _len_pref(_len_pref(signer_content))
    pair = struct.pack('<Q', 4 + len(value)) + struct.pack('<I', V2_SIG_ID) + value
    block_size = len(pair) + 8 + 16
    total_block = block_size + 8

    # content digests: three regions - zip entries (up to block start = cd_offset
    # of the unsigned file), central directory, and EOCD with its cd-offset field
    # pointing at the signing block start (which equals cd_offset here).
    eocd = bytearray(apk_bytes[eocd_off:])
    struct.pack_into('<I', eocd, 16, cd_offset)
    content = apk_bytes[:cd_offset] + apk_bytes[cd_offset:eocd_off] + bytes(eocd)
    real_digest = _chunked_digest(content)

    # second pass with real digest + signature
    signed_data, pub_der = make_value(real_digest)
    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    sig_entry = _len_pref(struct.pack('<I', SIG_ALG_RSA_SHA256) + _len_pref(signature))
    signatures_field = _len_pref(sig_entry)
    signer_content = (_len_pref(signed_data) + signatures_field +
                      _len_pref(pub_der))
    value = _len_pref(_len_pref(signer_content))
    pair = struct.pack('<Q', 4 + len(value)) + struct.pack('<I', V2_SIG_ID) + value
    assert len(pair) + 8 + 16 == block_size

    block = (struct.pack('<Q', block_size) + pair +
             struct.pack('<Q', block_size) + APK_SIG_BLOCK_MAGIC)

    new_eocd = bytearray(apk_bytes[eocd_off:])
    struct.pack_into('<I', new_eocd, 16, cd_offset + len(block))
    return apk_bytes[:cd_offset] + block + apk_bytes[cd_offset:eocd_off] + bytes(new_eocd)


def sign_apk(apk_bytes, key, cert, entries_meta):
    """
    Sign with v1 + v2.
    entries_meta: list of ZipEntry-like objects (name bytes/str, data bytes)
    that are IN apk_bytes, needed for v1 digests. META-INF/* must already be
    part of apk_bytes.
    """
    return sign_v2(apk_bytes, key, cert)
