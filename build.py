#!/usr/bin/env python3
"""
Build the Marvel & DC Comics Reader APK.

Toolchain (no Android SDK / JDK required):
  * aapt2      - real Android packaging tool (PyPI package `aapt2`)
  * android.jar- framework resources, from github.com/Sable/android-platforms
  * dexasm.py  - hand-rolled Dalvik DEX assembler (tools/dexasm.py)
  * signer.py  - pure-Python JAR (v1) + APK Signature Scheme v2 signing

Usage:  python3 build.py [--skip-verify]
Output: dist/marvel-dc-comics-reader.apk
"""
import glob
import os
import shutil
import struct
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import signer
from signer import ZipEntry, build_zip

AAPT2 = os.path.join(ROOT, 'tools', 'bin', 'aapt2', 'bin', 'Linux', 'aapt2')
ANDROID_JAR = os.path.join(ROOT, 'tools', 'android.jar')
APP = os.path.join(ROOT, 'app', 'src', 'main')
BUILD = os.path.join(ROOT, 'build')
DIST = os.path.join(ROOT, 'dist')
KEY_PATH = os.path.join(ROOT, 'keys', 'release.key.pem')
CERT_PATH = os.path.join(ROOT, 'keys', 'release.cert.pem')
APK_NAME = 'marvel-dc-comics-reader.apk'


def log(msg):
    print(f'\033[96m[build]\033[0m {msg}')


def ensure_tools():
    if not os.path.isfile(AAPT2):
        whl_dir = os.path.join(ROOT, 'tools', 'wheels')
        os.makedirs(whl_dir, exist_ok=True)
        log('fetching aapt2 wheel from PyPI...')
        subprocess.run([sys.executable, '-m', 'pip', 'download', '--no-deps', '-q',
                        '-d', whl_dir, 'aapt2==0.2.1'], check=True)
        whl = glob.glob(os.path.join(whl_dir, 'aapt2-*.whl'))[0]
        with zipfile.ZipFile(whl) as z:
            z.extract('aapt2/bin/Linux/aapt2', os.path.join(ROOT, 'tools', 'bin'))
        os.chmod(AAPT2, 0o755)
    if not os.path.isfile(ANDROID_JAR):
        log('fetching android.jar (Sable/android-platforms, android-34)...')
        tmp = '/tmp/android-platforms'
        if not os.path.isdir(os.path.join(tmp, 'android-34')):
            subprocess.run(['git', 'clone', '--depth', '1', '--filter=blob:none', '--sparse',
                            'https://github.com/Sable/android-platforms', tmp], check=True)
            subprocess.run(['git', '-C', tmp, 'sparse-checkout', 'set', 'android-34'], check=True)
        shutil.copy(os.path.join(tmp, 'android-34', 'android.jar'), ANDROID_JAR)


def compile_and_link():
    compiled = os.path.join(BUILD, 'compiled')
    shutil.rmtree(BUILD, ignore_errors=True)
    os.makedirs(compiled, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)

    log('aapt2 compile resources...')
    subprocess.run([AAPT2, 'compile', '--dir', os.path.join(APP, 'res'), '-o', compiled],
                   check=True)
    flats = sorted(glob.glob(os.path.join(compiled, '*.flat')))
    log(f'aapt2 link ({len(flats)} resource files)...')
    base_apk = os.path.join(BUILD, 'base.apk')
    subprocess.run([AAPT2, 'link', '-o', base_apk,
                    '-I', ANDROID_JAR,
                    '--manifest', os.path.join(APP, 'AndroidManifest.xml'),
                    '-A', os.path.join(APP, 'assets'),
                    '--min-sdk-version', '21', '--target-sdk-version', '34',
                    '--version-code', '1', '--version-name', '1.0'] + flats,
                   check=True)
    return base_apk


def build_dex():
    log('assembling classes.dex...')
    sys.path.insert(0, os.path.join(ROOT, 'app', 'src', 'dex'))
    import activity_def
    return activity_def.build_dex()


def make_unsigned(base_apk, dex):
    log('packaging APK...')
    entries = []
    with zipfile.ZipFile(base_apk) as z:
        for info in z.infolist():
            entries.append(ZipEntry(info.filename, z.read(info.filename),
                                    compress=info.compress_type != 0))
    # classes.dex first-ish, then the rest; assets already inside base apk
    out_entries = [ZipEntry('classes.dex', dex, compress=True)]
    out_entries += [e for e in entries if e.name != b'classes.dex']

    # v1 signature files
    if os.path.isfile(KEY_PATH):
        key, cert = signer.load_key_and_cert(KEY_PATH, CERT_PATH)
    else:
        os.makedirs(os.path.dirname(KEY_PATH), exist_ok=True)
        log('generating release signing key (keys/*.pem)...')
        key, cert = signer.generate_key_and_cert(KEY_PATH, CERT_PATH)
    manifest, sf, p7 = signer.sign_v1(out_entries, key, cert)
    out_entries.append(ZipEntry(b'META-INF/MANIFEST.MF', manifest, compress=False))
    out_entries.append(ZipEntry(b'META-INF/CERT.SF', sf, compress=False))
    out_entries.append(ZipEntry(b'META-INF/CERT.RSA', p7, compress=False))

    unsigned = build_zip(out_entries)
    log('signing (v1 JAR + v2 scheme)...')
    signed = signer.sign_v2(unsigned, key, cert)
    out = os.path.join(DIST, APK_NAME)
    with open(out, 'wb') as f:
        f.write(signed)
    return out


def verify(apk_path):
    log('verifying with androguard...')
    from androguard.core.apk import APK
    from androguard.core.dex import DEX
    a = APK(apk_path)
    assert a.is_valid_APK(), 'not a valid APK'
    assert a.is_signed(), 'not signed'
    m = a.get_android_manifest_xml()
    pkg = m.get('package')
    acts = a.get_activities()
    print(f'  package   : {pkg}')
    print(f'  version   : {a.get_androidversion_name()}')
    print(f'  activities: {acts}')
    print(f'  permissions: {a.get_permissions()}')
    files = set(a.get_files())
    for need in ('classes.dex', 'assets/index.html', 'resources.arsc',
                 'AndroidManifest.xml'):
        assert need in files, f'missing {need}'
    assert any(f.endswith('ic_launcher.png') for f in files), 'launcher icon missing'
    assert any(f.startswith('res/mipmap') for f in files), 'mipmap resource missing'
    print(f'  entries   : {len(files)} (dex, assets, icon, resources OK)')
    dex = DEX(a.get_file('classes.dex'))
    classes = [c.get_name() for c in dex.get_classes()]
    print(f'  dex classes: {classes}')
    for c in dex.get_classes():
        for meth in c.get_methods():
            print(f'    - {meth.get_name()}{meth.get_descriptor()}')
    assert any('MainActivity' in c for c in classes), 'MainActivity missing in dex'
    verify_signature(apk_path)
    print('\033[92mVERIFY OK\033[0m')


def verify_signature(apk_path):
    """Independently verify the v2 signature block and v1 digests."""
    import hashlib
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography import x509
    data = open(apk_path, 'rb').read()

    eocd = data.rfind(b'PK\x05\x06')
    cd_offset = struct.unpack('<I', data[eocd + 16:eocd + 20])[0]
    magic = data[cd_offset - 16:cd_offset]
    assert magic == b'APK Sig Block 42', 'v2 magic missing'
    size2 = struct.unpack('<Q', data[cd_offset - 24:cd_offset - 16])[0]
    block_start = cd_offset - (size2 + 8)

    # parse pairs
    off = block_start + 8
    v2 = None
    while off < cd_offset - 24:
        plen = struct.unpack('<Q', data[off:off + 8])[0]
        pid = struct.unpack('<I', data[off + 8:off + 12])[0]
        value = data[off + 12:off + 8 + plen]
        if pid == 0x7109871a:
            v2 = value
        off += 8 + plen
    assert v2, 'no v2 signature block'

    def lp(buf, o):
        n = struct.unpack('<I', buf[o:o + 4])[0]
        return buf[o + 4:o + 4 + n], o + 4 + n

    # v2 value: length-prefixed sequence of length-prefixed signers
    signers_seq, _ = lp(v2, 0)
    signer, _ = lp(signers_seq, 0)
    signed_data, o = lp(signer, 0)
    sig_field, o = lp(signer, o)
    pub_der, o = lp(signer, o)

    digests_field, o2 = lp(signed_data, 0)
    certs_field, o2 = lp(signed_data, o2)
    attrs_field, o2 = lp(signed_data, o2)

    dig_entry, _ = lp(digests_field, 0)
    alg = struct.unpack('<I', dig_entry[0:4])[0]
    digest, _ = lp(dig_entry, 4)
    assert alg == 0x0103, f'unexpected sig alg {alg:#x}'

    cert_der, _ = lp(certs_field, 0)      # certs entries: [u32 len][cert]
    sig_entry, _ = lp(sig_field, 0)       # sig entry: [u32 alg][u32 len][sig]
    signature, _ = lp(sig_entry, 4)

    # recompute content digest
    eocd_mod = bytearray(data[eocd:])
    struct.pack_into('<I', eocd_mod, 16, block_start)
    content = data[:block_start] + data[cd_offset:eocd] + bytes(eocd_mod)
    CHUNK = 1024 * 1024
    h = hashlib.sha256()
    for i in range(0, len(content), CHUNK):
        chunk = content[i:i + CHUNK]
        h.update(b'\xa5' + struct.pack('<I', len(chunk)) + chunk)
    assert h.digest() == digest, 'v2 content digest mismatch'

    # verify RSA signature over signed_data
    cert = x509.load_der_x509_certificate(cert_der)
    pub = cert.public_key()
    assert isinstance(pub, rsa.RSAPublicKey)
    pub.verify(signature, signed_data, padding.PKCS1v15(), hashes.SHA256())
    assert pub.public_bytes(serialization.Encoding.DER,
                            serialization.PublicFormat.SubjectPublicKeyInfo) == pub_der
    print(f'  v2 signature: OK (RSA-2048/SHA-256, CN={cert.subject.rfc4514_string()})')

    # v1: check META-INF digests match entry contents
    import zipfile
    with zipfile.ZipFile(apk_path) as z:
        manifest = z.read('META-INF/MANIFEST.MF').decode('utf-8')
        import base64
        count = 0
        for entry in manifest.split('\r\n\r\n'):
            if 'Name: ' not in entry:
                continue
            name = entry.split('Name: ')[1].split('\r\n')[0]
            if 'SHA-256-Digest: ' not in entry:
                continue
            want = entry.split('SHA-256-Digest: ')[1].split('\r\n')[0]
            got = base64.b64encode(hashlib.sha256(z.read(name)).digest()).decode()
            assert got == want, f'v1 digest mismatch for {name}'
            count += 1
        from cryptography.hazmat.primitives.serialization import pkcs7
        pkcs7.load_der_pkcs7_certificates(z.read('META-INF/CERT.RSA'))
    print(f'  v1 signature: OK ({count} entries digested, PKCS#7 cert bundle parses)')


def main():
    skip_verify = '--skip-verify' in sys.argv
    ensure_tools()
    base_apk = compile_and_link()
    dex = build_dex()
    apk = make_unsigned(base_apk, dex)
    size = os.path.getsize(apk)
    log(f'APK written: {apk} ({size/1e6:.2f} MB)')
    if not skip_verify:
        try:
            verify(apk)
        except ImportError:
            log('androguard not installed (pip install androguard) - skipping verify')
    print(apk)


if __name__ == '__main__':
    main()
