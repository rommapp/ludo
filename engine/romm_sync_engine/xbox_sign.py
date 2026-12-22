"""Signatures in original Xbox saves, moved from one console to another.

Many games sign their saves (XAPI's XCalculateSignature) and call one whose
signature is wrong damaged:

    roamable = HMAC-SHA1(title's key, data)
    locked   = HMAC-SHA1(console's hard disk key, roamable)

Every xemu install makes up a hard disk key, so a locked save opens on no other
one. hakuX, which Argosy syncs, signs with an all-zero title key and, unless
the console was given its own, one hard disk key all installs share. That form
(``SHARED``) is what goes on the server; ``resign`` turns it into a device's own
and back. A signature is only replaced when it checks with a key we hold, so a
file that isn't signed, or was signed by an unknown console, stays as it is.

Where games put the signature follows hakuX's SaveResigner, which has it from
XSavSig's list. xemu's title key needs the certificate key: that is read from
the user's own BIOS files, never kept.
"""
import hashlib
import hmac
import io
import os
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

_ZERO = bytes(16)
SHARED_HD_KEY = b'0000000001' + bytes([0x00, 0x50, 0xF2, 0x00, 0x00, 0x01])
_MAX_FILE = 64 << 20
_UNSIGNED = frozenset(['titlemeta.xbx', 'titleimage.xbx', 'savemeta.xbx', 'saveimage.xbx'])


def _hmac(key, data):
    return hmac.new(key, data, hashlib.sha1).digest()


@dataclass(frozen=True)
class Console:
    """What one console signs a game's saves with."""
    title_key: bytes
    hd_key: bytes

    def sign(self, data, locked):
        sig = _hmac(self.title_key, data)
        return _hmac(self.hd_key, sig) if locked else sig


SHARED = Console(_ZERO, SHARED_HD_KEY)


# ── The console's EEPROM ────────────────────────────────────────────────────
# Its first 0x30 bytes are a hash, then (RC4) a confounder, the hard disk key
# and the region. The keys to it are public only as SHA-1 states: HMAC's inner
# and outer hash after the key's own block. hashlib can't resume from a state.
_EEPROM_KEYS = (
    ((0x72127625, 0x336472B9, 0xBE609BEA, 0xF55E226B, 0x99958DAC),      # 1.0
     (0x76441D41, 0x4DE82659, 0x2E8EF85E, 0xB256FACA, 0xC4FE2DE8)),
    ((0x39B06E79, 0xC9BD25E8, 0xDBC6B498, 0x40B4389D, 0x86BBD7ED),      # 1.1-1.4
     (0x9B49BED3, 0x84B430FC, 0x6B8749CD, 0xEBFE5FE5, 0xD96E7393)),
    ((0x8058763A, 0xF97D4E0E, 0x865A9762, 0x8A3D920D, 0x08995B2C),      # 1.6
     (0x01075307, 0xA2F1E037, 0x1186EEEA, 0x88DA9992, 0x168A5609)),
    ((0x85F9E51A, 0xE04613D2, 0x6D86A50C, 0x77C32E3C, 0x4BD717A4),      # debug
     (0x5D7A9C6B, 0xE1922BEB, 0xB82CCDBC, 0x3137AB34, 0x486B52B3)),
)
_SHA1_START = (0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0)


def _rol(x, n):
    return ((x << n) | (x >> (32 - n))) & 0xffffffff


def _sha1_block(state, block):
    w = list(struct.unpack('>16I', block))
    for t in range(16, 80):
        w.append(_rol(w[t - 3] ^ w[t - 8] ^ w[t - 14] ^ w[t - 16], 1))
    a, b, c, d, e = state
    for t in range(80):
        if t < 20:
            f, k = (b & c) | (~b & d), 0x5A827999
        elif t < 40:
            f, k = b ^ c ^ d, 0x6ED9EBA1
        elif t < 60:
            f, k = (b & c) | (b & d) | (c & d), 0x8F1BBCDC
        else:
            f, k = b ^ c ^ d, 0xCA62C1D6
        a, b, c, d, e = (_rol(a, 5) + f + e + k + w[t]) & 0xffffffff, a, _rol(b, 30), c, d
    return tuple((x + y) & 0xffffffff for x, y in zip(state, (a, b, c, d, e)))


def _state_hmac(states, data):
    """HMAC-SHA1 of up to 55 bytes, from the key's two states."""
    for state in states:
        block = data + b'\x80' + bytes(55 - len(data)) + struct.pack('>Q', (64 + len(data)) * 8)
        data = struct.pack('>5I', *_sha1_block(state, block))
    return data


def _rc4(key, data):
    s, j = list(range(256)), 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    i, j, out = 0, 0, bytearray()
    for x in data:
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out.append(x ^ s[(s[i] + s[j]) & 255])
    return bytes(out)


def hd_key(eeprom):
    """The hard disk key in an EEPROM image, or None when it can't be read."""
    if len(eeprom) != 256:
        return None
    digest = eeprom[:20]
    for states in _EEPROM_KEYS:
        plain = _rc4(_state_hmac(states, digest), eeprom[20:48])
        if _state_hmac(states, plain) == digest:
            return plain[8:24]
    return None


def _checksum(data):
    total = sum(struct.unpack(f'<{len(data) // 4}I', data))
    return ~((total >> 32) + (total & 0xffffffff)) & 0xffffffff


def make_eeprom(region=1):
    """A new retail 1.0 console's EEPROM, holding the shared hard disk key.

    For an emulator that has never run: it would make up its own on its first
    start, after the save for that start was signed.
    """
    pal = region == 4
    rom = bytearray(256)
    states = _EEPROM_KEYS[0]
    plain = os.urandom(8) + SHARED_HD_KEY + struct.pack('<I', region)
    digest = _state_hmac(states, plain)
    rom[:48] = digest + _rc4(_state_hmac(states, digest), plain)
    rom[0x34:0x40] = bytes(0x30 + b % 10 for b in os.urandom(12))       # serial
    rom[0x40:0x46] = bytes([0x00, 0x50, 0xF2]) + os.urandom(3)          # MAC
    rom[0x48:0x58] = os.urandom(16)                                     # online key
    struct.pack_into('<I', rom, 0x58, 0x00800300 if pal else 0x00400100)
    struct.pack_into('<I', rom, 0x90, 1)                                # English
    struct.pack_into('<I', rom, 0xBC, 2 if pal else 1)                  # DVD region
    struct.pack_into('<I', rom, 0x30, _checksum(bytes(rom[0x34:0x60])))
    struct.pack_into('<I', rom, 0x60, _checksum(bytes(rom[0x64:0xC0])))
    return bytes(rom)


# ── The game's key ──────────────────────────────────────────────────────────

def certificate_key(mcpx, flash):
    """The key a real kernel derives title keys with, from the BIOS files: it
    follows the EEPROM key in the loader the MCPX 1.0 boot ROM decrypts."""
    if len(mcpx) != 512 or len(flash) < 0x40000:
        return None
    loader = _rc4(mcpx[0x1A5:0x1B5], flash[-0x6200:-0x200])
    inner = {states[0] for states in _EEPROM_KEYS}
    offsets = range(len(loader) - 32)
    for at in sorted(offsets, key=lambda o: o % 4 != 0):    # aligned ones first
        key = loader[at:at + 16]
        if len(set(key)) < 8:
            continue
        block = bytes(b ^ 0x36 for b in key) + b'\x36' * 48
        if _sha1_block(_SHA1_START, block) in inner:
            return loader[at + 16:at + 32]
    return None


# Where the game partition starts: a trimmed image, then full disc dumps.
_DISC_STARTS = (0, 0x18300000, 0x0FD90000, 0x02080000)
_DISC_MAGIC = b'MICROSOFT*XBOX*MEDIA'


def disc_signature_key(disc, title_id):
    """The signature key in the certificate of the disc's default.xbe (or of
    ``disc``, when it is an XBE itself), or None."""
    try:
        with open(disc, 'rb') as f:
            if f.read(4) == b'XBEH':
                return _xbe_certificate_key(f, 0, title_id)
            for start in _DISC_STARTS:
                f.seek(start + 0x10000)
                head = f.read(28)
                if head[:20] == _DISC_MAGIC:
                    return _xbe_key(f, start, *struct.unpack('<II', head[20:]), title_id)
    except (OSError, struct.error):
        pass
    return None


def _xbe_key(f, start, sector, size, title_id):
    if size > 1 << 20:
        return None
    f.seek(start + sector * 2048)
    table = f.read(size)
    todo, seen = [0], set()
    while todo:
        at = todo.pop()
        if at in seen or at + 14 > len(table):
            continue
        seen.add(at)
        left, right, where, _length, _attr, n = struct.unpack_from('<HHIIBB', table, at)
        if table[at + 14:at + 14 + n].lower() == b'default.xbe':
            return _xbe_certificate_key(f, start + where * 2048, title_id)
        todo.extend(o * 4 for o in (left, right) if o not in (0, 0xffff))
    return None


def _xbe_certificate_key(f, xbe, title_id):
    f.seek(xbe)
    head = f.read(0x178)
    if head[:4] != b'XBEH':
        return None
    base, cert = struct.unpack_from('<I', head, 0x104)[0], struct.unpack_from('<I', head, 0x118)[0]
    if cert < base:
        return None
    f.seek(xbe + cert - base)
    data = f.read(0xD0)
    if len(data) < 0xD0 or struct.unpack_from('<I', data, 8)[0] != int(title_id, 16):
        return None
    return data[0xC0:0xD0]


def title_key(cert_key, signature_key):
    return _hmac(cert_key, signature_key)[:16]


# ── Signatures in files ─────────────────────────────────────────────────────

@dataclass
class _Hit:
    start: int          # the signed data
    end: int
    locked: bool
    holder: str         # the file with the signature, and where in it
    at: int


def _find(name, data, siblings, consoles):
    """The signature over ``data`` that one of ``consoles`` made, or None.

    At the file's start, at 4 or at its end, the end also being the one before
    any padding; else in a small file beside it.
    """
    whole = len(data)
    lengths = dict.fromkeys((whole, len(data.rstrip(b'\0')), len(data.rstrip(b' '))))
    for length in (n for n in lengths if n > 20):
        ends = sorted({e for e in (length - 24, length - 20, length - 4, length) if e > 0})
        for start in (0, 4, 20, 24):
            for console in consoles:
                h, done = hmac.new(console.title_key, b'', hashlib.sha1), start
                for end in ends:
                    if end <= start:
                        continue
                    h.update(memoryview(data)[done:end])
                    done = end
                    roamable = h.digest()
                    for locked, sig in ((False, roamable), (True, _hmac(console.hd_key, roamable))):
                        for at in (0, 4, length - 24, length - 20):
                            if at < 0 or at + 20 > length or (at + 20 > start and at < end):
                                continue
                            if data[at:at + 20] == sig:
                                return _Hit(start, end, locked, name, at)
                        if start == 0 and end == whole:
                            for other, content in siblings:
                                at = content.find(sig)
                                if at >= 0:
                                    return _Hit(start, end, locked, other, at)
    return None


def resign(unit, sources, target):
    """``unit`` (a zip's bytes) with every signature made by one of ``sources``
    replaced by ``target``'s. The same bytes come back when there is none."""
    with zipfile.ZipFile(io.BytesIO(unit)) as z:
        infos = z.infolist()
        files = {i.filename: z.read(i) for i in infos
                 if not i.is_dir() and i.file_size <= _MAX_FILE}
    sources = [target] + [s for s in dict.fromkeys(sources) if s != target]
    found = []
    for name, data in files.items():
        folder, _, base = name.rpartition('/')
        if len(data) <= 20 or base.lower() in _UNSIGNED:
            continue
        siblings = [(n, d) for n, d in files.items()
                    if n != name and n.rpartition('/')[0] == folder and 20 <= len(d) <= 4096]
        hit = _find(name, data, siblings, sources)
        if hit:
            found.append((name, hit))
    # A file that holds others' signatures may sign itself over them: it is last.
    holders = {hit.holder for name, hit in found if hit.holder != name}
    changed = False
    for name, hit in sorted(found, key=lambda f: f[0] in holders):
        sig = target.sign(files[name][hit.start:hit.end], hit.locked)
        old = files[hit.holder]
        new = old[:hit.at] + sig + old[hit.at + 20:]
        changed |= new != old
        files[hit.holder] = new
    if not changed:
        return unit
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(unit)) as src, zipfile.ZipFile(out, 'w') as dst:
        for info in infos:
            data = files.get(info.filename)
            dst.writestr(info, src.read(info) if data is None else data)
    return out.getvalue()
