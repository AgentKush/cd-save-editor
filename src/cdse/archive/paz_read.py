"""Read one file out of the game's archives."""
from __future__ import annotations

import logging
import math
import os
import struct
from collections import Counter
from pathlib import Path

from cdse.archive.paz_crypto import decrypt, lz4_decompress
from cdse.archive.paz_parse import PazEntry, parse_pamt

logger = logging.getLogger(__name__)
#: Bytes sampled when testing whether a stored entry is ciphertext.
#: ChaCha20 is a stream cipher keyed from offset 0, so decrypting a
#: prefix yields the same bytes as the prefix of a full decrypt --
#: verified against a real overlay at 1 KB, 4 KB and 8 KB.
_ENCRYPTION_PROBE_BYTES = 64 * 1024
#: A stored entry is only probed when it looks random. Real game tables
#: are 47-64% zero bytes; ChaCha20 output is about 1 in 256. The gate
#: keeps the probe (and its decrypt) off every ordinary file.
_CIPHERTEXT_MAX_ZERO_FRACTION = 0.05
#: Minimum entropy DROP, in bits/byte, before a decrypt is believed.
#: Measured: genuinely encrypted content falls 3.26-4.29 bits when
#: decrypted, because decryption reveals structure. Nothing else can --
#: "decrypting" plaintext re-randomises it, so the change is 0 or
#: negative: a plaintext game table goes UP 4.29-4.75, and an
#: already-compressed payload stored as-is moves 0.002-0.014 the wrong
#: way, and realistic content never came within 0.7 of the threshold
#: across 42,000 trials.
#:
#: The "never approached from the false side" claim does NOT hold at small
#: sizes, which is why _MIN_PROBE_BYTES below is 1024 rather than 256. On
#: a 256-byte block with a deliberately flat byte histogram -- the worst
#: case for this test -- the drop is ~0.82 on average and crosses 1.0 for
#: roughly 1 key in 1000, because at that size the entropy estimate is
#: noisy enough for the keystream to cancel structure by chance. Measured
#: max drop by size: 256 -> +1.01, 512 -> +0.54, 1024 -> +0.25,
#: 2048 -> +0.12. At 1024 the margin is 4x and nothing fires.
_MIN_ENTROPY_DROP = 1.0
#: Smallest entry the probe will judge. Below this the entropy estimate is
#: too noisy to separate ciphertext from a high-entropy plaintext block:
#: at 256 bytes a flat-histogram block false-fires for about 1 key in
#: 1000. 1024 leaves a 4x margin. Entries smaller than this are simply not
#: examined, which is the pre-existing behaviour for them anyway.
_MIN_PROBE_BYTES = 1024


def _shannon_entropy(data: bytes) -> float:
    """Bits per byte. 8.0 is uniformly random."""
    if not data:
        return 0.0
    counts = Counter(data)
    n = len(data)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _looks_encrypted(raw: bytes, basename: str) -> bool:
    """True when ``raw`` is ciphertext that ``decrypt`` can open.

    Decides by comparison, never by a threshold on ``raw`` alone: a
    stored-uncompressed entry may legitimately BE high-entropy plaintext
    (an already-compressed payload), and that is indistinguishable from
    ciphertext by entropy, zero-fraction or any other property of the
    bytes in isolation. What separates them is what decryption DOES --
    it reveals structure in real ciphertext and adds noise to anything
    else, so the test is directional and cannot fire on plaintext.
    """
    if len(raw) < _MIN_PROBE_BYTES:
        return False                      # too small to measure reliably
    sample = raw[:_ENCRYPTION_PROBE_BYTES]
    if sample.count(0) / len(sample) > _CIPHERTEXT_MAX_ZERO_FRACTION:
        return False                      # far too structured to be cipher
    try:
        opened = decrypt(sample, basename)
    except Exception:
        return False
    if len(opened) != len(sample):
        return False
    return (_shannon_entropy(sample) - _shannon_entropy(opened)
            >= _MIN_ENTROPY_DROP)


_BC_BLOCK_BYTES_BY_FOURCC = {
    b"DXT1": 8, b"ATI1": 8, b"BC4U": 8, b"BC4S": 8,
    b"DXT3": 16, b"DXT5": 16, b"ATI2": 16, b"BC5U": 16, b"BC5S": 16,
}
_BC_BLOCK_BYTES_BY_DXGI = {
    70: 8, 71: 8, 72: 8, 73: 16, 74: 16, 75: 16, 76: 16, 77: 16, 78: 16,
    79: 8, 80: 8, 81: 8, 82: 16, 83: 16, 84: 16, 94: 16, 95: 16, 96: 16,
    97: 16, 98: 16, 99: 16,
}


def dds_plain_layout(
    dds_bytes: bytes,
) -> tuple[int, list[int], int] | None:
    """Return ``(header_size, mip_sizes, plain_size)`` for a block-compressed
    DDS, or ``None`` when the format is not one ``_build_dds_partial_payload``
    lays out (or the bytes are not a DDS).

    ``mip_sizes`` are the per-mip byte sizes of one surface (one array slice,
    one cube face, one depth slice), the sizes ``_build_dds_partial_payload``
    writes into ``m1..m4``. ``plain_size`` is the size of the whole plain
    file the header describes: header plus every mip of every array slice,
    cube face and volume slice. Faces, array slices and volume depth are
    counted the same way as ``pathc_handler.get_dds_metadata``.
    """
    if len(dds_bytes) < 128 or dds_bytes[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<II", dds_bytes, 12)
    depth = struct.unpack_from("<I", dds_bytes, 24)[0]
    mip_count = min(max(1, struct.unpack_from("<I", dds_bytes, 28)[0]), 32)
    fourcc = dds_bytes[84:88]
    caps2 = struct.unpack_from("<I", dds_bytes, 112)[0]
    is_dx10 = fourcc == b"DX10" and len(dds_bytes) >= 148
    header_size = 148 if is_dx10 else 128
    dxgi = misc = None
    array_size = 1
    if is_dx10:
        dxgi, _dim, misc, arr = struct.unpack_from("<4I", dds_bytes, 128)
        array_size = max(1, arr)
    block_bytes = _BC_BLOCK_BYTES_BY_FOURCC.get(fourcc)
    if block_bytes is None and dxgi is not None:
        block_bytes = _BC_BLOCK_BYTES_BY_DXGI.get(dxgi)
    if not block_bytes:
        return None
    cube = bool(caps2 & 0x200) or bool(is_dx10 and misc & 0x4)
    faces = 6 if cube else 1
    w, h = max(1, width), max(1, height)
    d = 1 if cube else max(1, depth)
    mip_sizes: list[int] = []
    total = 0
    for _ in range(mip_count):
        size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block_bytes
        mip_sizes.append(size)
        total += size * d * faces * array_size
        w, h, d = max(1, w // 2), max(1, h // 2), max(1, d // 2)
    return header_size, mip_sizes, header_size + total


def _dds_rest_after_lz4_first_mip(header: bytes, payload_body: bytes,
                                  m1: int, first_len: int) -> bytes:
    """The raw mips that follow an LZ4 first mip in a DDS partial payload.

    A Pearl Abyss partial payload (``_build_dds_partial_payload``) is the
    header, the first mip as ``m1`` bytes of LZ4, then every later mip (and
    array slice) raw, then the app's zero padding. The LZ4 block decodes to
    the first mip only, so without this the entry lost every later mip: a
    64x64 DXT5 with 3 mips came back 4,224 bytes instead of 5,504.

    Returns the bytes the header says follow the first mip, or ``b""`` when
    the header does not describe a first mip of ``first_len`` bytes or the
    payload is too short to hold the rest (then nothing changes).
    """
    layout = dds_plain_layout(header)
    if layout is None or len(header) < 40:
        return b""
    hs, mip_sizes, plain_size = layout
    m2 = struct.unpack_from("<I", header, 36)[0]
    if hs != len(header) or first_len != mip_sizes[0] or m2 != first_len:
        return b""
    rest = plain_size - hs - first_len
    tail = payload_body[m1:m1 + rest]
    return tail if rest > 0 and len(tail) == rest else b""


def _dds_from_per_mip_payload(raw: bytes) -> bytes | None:
    """Decode a DDS stored the way the game's own archives store it, or
    ``None`` when ``raw`` is not that form.

    There ``dwReserved1[k]`` is the stored size of mip ``k`` for each of the
    first four mips: LZ4 when smaller than the mip, plain when equal. Later
    mips are plain. (the app's own payload has the first mip's plain size in
    slot 1 instead, see :func:`_dds_rest_after_lz4_first_mip`.) Reading only
    the first chunk lost every later mip while the header kept describing
    them.

    The result is the whole plain texture. Its sizes are updated to the
    plain ones: the old ones describe chunks that are no longer there.
    """
    layout = _dds_surface_layout(raw)
    if layout is None:
        return None
    hs, mip_sizes, surfaces = layout
    if hs != 128 or surfaces != 1:
        return None        # DX10 (kept as stored), array or cube map
    n = min(4, len(mip_sizes))
    m = struct.unpack_from("<4I", raw, 32)
    if (not 0 < m[0] < mip_sizes[0] or any(m[n:])
            or any(not 0 < m[k] <= mip_sizes[k] for k in range(1, n))):
        return None
    end = hs + sum(m[:n]) + sum(mip_sizes[n:])
    if len(raw) < end or any(raw[end:]):
        return None
    out = bytearray(raw[:hs])
    pos = hs
    for size, stored in zip(mip_sizes, m[:n]):
        chunk = raw[pos:pos + stored]
        pos += stored
        if stored < size:
            try:
                chunk = lz4_decompress(chunk, size)
            except Exception:
                return None
            if len(chunk) != size:
                return None
        out += chunk
    out += raw[pos:end]
    struct.pack_into("<4I", out, 32, *(mip_sizes + [0, 0, 0])[:4])
    return bytes(out)


def decompress_entry(raw: bytes, entry: PazEntry) -> bytes:
    """Decompress raw PAZ entry bytes based on the entry's compression type.

    Handles type 0x01 (DDS split: 128-byte header + LZ4 body, where an LZ4
    first mip is followed by the later mips raw), type 0x02 (fully LZ4
    compressed), and uncompressed entries.
    Detects encryption automatically and corrects entry._encrypted_override.
    """
    basename = os.path.basename(entry.path)

    if entry.compression_type == 1:
        per_mip = _dds_from_per_mip_payload(raw)
        if per_mip is not None:
            return per_mip
        DDS_HEADER_SIZE = 128
        header = raw[:DDS_HEADER_SIZE]
        compressed_body = raw[DDS_HEADER_SIZE:]
        body_orig_size = entry.orig_size - DDS_HEADER_SIZE

        # The DDS header may store the inner LZ4 compressed size at offset 32.
        # When comp_size == orig_size (padded DDS), the full body includes
        # LZ4 data + zero padding. Use the header field to read only the
        # actual LZ4 bytes, falling back to the full body if not available.
        inner_comp_size = 0
        if len(header) >= 36:
            inner_comp_size = struct.unpack_from("<I", header, 32)[0]
        if inner_comp_size > 0 and inner_comp_size < len(compressed_body):
            lz4_input = compressed_body[:inner_comp_size]
        else:
            lz4_input = compressed_body

        try:
            body = lz4_decompress(lz4_input, body_orig_size)
            if lz4_input is not compressed_body:
                body += _dds_rest_after_lz4_first_mip(
                    header, compressed_body, inner_comp_size, len(body))
        except Exception:
            # Retry with full body (vanilla entries without header field)
            if lz4_input is not compressed_body:
                try:
                    body = lz4_decompress(compressed_body, body_orig_size)
                except Exception:
                    try:
                        decrypted = decrypt(compressed_body, basename)
                        body = lz4_decompress(decrypted, body_orig_size)
                        if not entry._encrypted_override:
                            logger.info("Corrected encrypted flag for %s (DDS split, actually encrypted)",
                                        entry.path)
                            entry._encrypted_override = True
                    except Exception:
                        # All decompression failed, DX10 multi-mip raw passthrough
                        logger.debug("DDS %s: returning raw (DX10 multi-mip)", entry.path)
                        return raw
            else:
                try:
                    decrypted = decrypt(compressed_body, basename)
                    body = lz4_decompress(decrypted, body_orig_size)
                    if not entry._encrypted_override:
                        logger.info("Corrected encrypted flag for %s (DDS split, actually encrypted)",
                                    entry.path)
                        entry._encrypted_override = True
                except Exception:
                    # All decompression failed, DX10 multi-mip raw passthrough
                    logger.debug("DDS %s: returning raw (DX10 multi-mip)", entry.path)
                    return raw
        return header + body

    # Types 3 (zlib) and 4 (QuickLZ) are declared in the PAMT flags but
    # not implemented anywhere in the app. Falling through used to treat
    # them as raw bytes while the flags still said "compressed", which
    # corrupts the slot on repack. Refuse loudly instead; callers turn
    # this into a per-file error.
    if entry.compression_type in (3, 4):
        raise ValueError(
            f"unsupported compression type {entry.compression_type} "
            f"for {entry.path}")

    if entry.compressed and entry.compression_type == 2:
        try:
            result = lz4_decompress(raw, entry.orig_size)
        except Exception:
            decrypted = decrypt(raw, basename)
            result = lz4_decompress(decrypted, entry.orig_size)
            if not entry._encrypted_override:
                logger.info("Corrected encrypted flag for %s (was False, actually encrypted)",
                            entry.path)
                entry._encrypted_override = True
            return result
        if entry._encrypted_override is None and entry.encrypted:
            # False-positive scenario: PazEntry.encrypted has no real
            # flag to read, so it guesses from the extension (.xml /
            # .css / .html / .js under ui paths). This entry decoded
            # with plain LZ4 and NO decryption, so the payload is
            # stored as plaintext and the heuristic guessed wrong.
            # Clear the override so repack does not ChaCha20-encrypt
            # a plaintext slot (the game would then read cipher bytes
            # where it expects plaintext).
            logger.info(
                "Corrected encrypted flag for %s (heuristic said "
                "encrypted, plain LZ4 decode succeeded)", entry.path)
            entry._encrypted_override = False
        return result

    if entry.encrypted:
        return decrypt(raw, basename)

    # Uncompressed entry, and the filename heuristic said "plaintext".
    # The heuristic only knows ui/ text formats (.xml/.css/.html/.js), so
    # a mod-authored overlay that encrypts anything else -- a .pabgb game
    # table, say -- was returned as raw ciphertext and looked like a
    # corrupt file rather than an encrypted one. Every compressed path
    # above already self-corrects (LZ4 fails -> retry via decrypt); this
    # was the one route with no detection at all.
    if _looks_encrypted(raw, basename):
        logger.info(
            "Corrected encrypted flag for %s (stored uncompressed, "
            "content is ChaCha20 ciphertext)", entry.path)
        entry._encrypted_override = True
        return decrypt(raw, basename)

    return raw


def _extract_from_paz(entry: PazEntry, paz_path: str | None = None) -> bytes:
    """Read a file entry from its PAZ archive and return decompressed plaintext.

    Args:
        entry: PAMT entry describing the file location and format
        paz_path: override PAZ file path (default: entry.paz_file).
                  Use when reading from a mod's PAZ copy instead of the game file.

    If the PAMT encrypted flag is wrong (file is actually encrypted),
    corrects entry.encrypted so repack_entry_bytes will re-encrypt.

    Handles compression type 0x01 (128-byte DDS header + LZ4 body)
    and type 0x02 (fully LZ4 compressed).
    """
    with open(paz_path or entry.paz_file, "rb") as f:
        f.seek(entry.offset)
        raw = f.read(entry.comp_size)
    return decompress_entry(raw, entry)
# Block compression sizes by DDS FourCC
_BC_BLOCK_BYTES_BY_FOURCC = {
    b"DXT1": 8, b"ATI1": 8, b"BC4U": 8, b"BC4S": 8,
    b"DXT3": 16, b"DXT5": 16, b"ATI2": 16, b"BC5U": 16, b"BC5S": 16,
}
# Block compression sizes by DXGI format ID
_BC_BLOCK_BYTES_BY_DXGI = {
    70: 8, 71: 8, 72: 8, 73: 16, 74: 16, 75: 16, 76: 16, 77: 16, 78: 16,
    79: 8, 80: 8, 81: 8, 82: 16, 83: 16, 84: 16, 94: 16, 95: 16, 96: 16,
    97: 16, 98: 16, 99: 16,
}
_DXGI_BITS_PER_PIXEL = {
    2: 128, 3: 128, 4: 128,   # R32G32B32A32_*
    10: 64, 11: 64, 12: 64, 13: 64, 14: 64,  # R16G16B16A16_*
    16: 64, 17: 64, 18: 64,   # R32G32_*
    24: 32, 28: 32, 29: 32, 30: 32, 31: 32, 32: 32,
    34: 32, 35: 32, 36: 32, 37: 32, 38: 32,  # R16G16_*
    41: 32, 42: 32, 43: 32,   # R32_*
    49: 16, 50: 16, 51: 16, 52: 16,  # R8G8_*
    54: 16, 56: 16, 57: 16, 58: 16, 59: 16,  # R16_*
    61: 8, 62: 8, 63: 8, 64: 8, 65: 8,       # R8_* / A8_*
    87: 32, 88: 32, 91: 32,   # B8G8R8A8_*
}
# Legacy D3DFMT numeric FourCCs (used by uncompressed 16/32-bit float/int DDS)
_D3DFMT_BITS_PER_PIXEL = {
    36: 64,   # D3DFMT_A16B16G16R16
    110: 64,  # D3DFMT_Q16W16V16U16
    111: 16,  # D3DFMT_R16F
    112: 32,  # D3DFMT_G16R16F
    113: 64,  # D3DFMT_A16B16G16R16F
    114: 32,  # D3DFMT_R32F
    115: 64,  # D3DFMT_G32R32F
    116: 128, # D3DFMT_A32B32G32R32F
}
# Uncompressed DXGI formats the size check knows besides
# _DXGI_BITS_PER_PIXEL (kept separate so PATHC records stay as they are).
_DXGI_EXTRA_BITS_PER_PIXEL = {
    1: 128,                          # R32G32B32A32_TYPELESS
    6: 96, 7: 96, 8: 96,             # R32G32B32_*
    9: 64, 15: 64,                   # R16G16B16A16 / R32G32 TYPELESS
    19: 64, 20: 64, 21: 64, 22: 64,  # R32G8X24 / D32_FLOAT_S8X24
    23: 32, 25: 32, 26: 32, 27: 32,  # R10G10B10A2, R11G11B10, R8G8B8A8
    33: 32, 39: 32, 40: 32,          # R16G16 / R32 TYPELESS, D32_FLOAT
    44: 32, 45: 32, 46: 32, 47: 32,  # R24G8 / D24S8
    48: 16, 53: 16, 55: 16, 60: 8,   # R8G8 / R16 TYPELESS, D16, R8
    67: 32,                          # R9G9B9E5_SHAREDEXP
    85: 16, 86: 16,                  # B5G6R5, B5G5R5A1
    89: 32, 90: 32, 92: 32, 93: 32,  # B8G8R8A8 / B8G8R8X8 variants
    115: 16,                         # B4G4R4A4
}


def _dds_surface_layout(data: bytes) -> tuple[int, list[int], int] | None:
    """Return ``(header_size, mip_sizes, surfaces)`` for a DDS header.

    ``mip_sizes`` are the packed byte sizes of every mip of one surface
    (each holding all its volume slices); ``surfaces`` is the number of
    array slices times cube faces. ``None`` when the bytes are not a DDS
    or the pixel format cannot be sized (see :func:`dds_expected_size`).
    """
    if len(data) < 128 or data[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<II", data, 12)
    depth, raw_mips = struct.unpack_from("<II", data, 24)
    mips = min(max(1, raw_mips), 32)
    pf_flags, pf_fourcc, pf_rgb_bits = struct.unpack_from("<3I", data, 80)
    caps2 = struct.unpack_from("<I", data, 112)[0]
    fourcc = data[84:88]

    is_dx10 = fourcc in (b"DX10", b"GLI1")
    if is_dx10 and len(data) < 148:
        return None
    header_size = 148 if is_dx10 else 128
    block_bytes = 0
    bpp = 0
    faces = 1
    arrays = 1
    volume = False
    if is_dx10:
        dxgi, dim, misc, arr = struct.unpack_from("<4I", data, 128)
        block_bytes = _BC_BLOCK_BYTES_BY_DXGI.get(dxgi, 0)
        if not block_bytes:
            bpp = (_DXGI_BITS_PER_PIXEL.get(dxgi)
                   or _DXGI_EXTRA_BITS_PER_PIXEL.get(dxgi, 0))
        volume = dim == 4  # D3D10_RESOURCE_DIMENSION_TEXTURE3D
        if not volume:
            arrays = max(1, arr)
            if misc & 0x4:  # D3D11_RESOURCE_MISC_TEXTURECUBE
                faces = 6
    else:
        if pf_flags & 0x4:  # DDPF_FOURCC
            block_bytes = _BC_BLOCK_BYTES_BY_FOURCC.get(fourcc, 0)
            if not block_bytes:
                bpp = _D3DFMT_BITS_PER_PIXEL.get(pf_fourcc, 0)
        elif pf_flags & (0x40 | 0x20000 | 0x2):
            # DDPF_RGB / DDPF_LUMINANCE / DDPF_ALPHA: dwRGBBitCount.
            bpp = pf_rgb_bits if pf_rgb_bits % 8 == 0 else 0
        if caps2 & 0x200:  # DDSCAPS2_CUBEMAP
            faces = (caps2 & 0xFC00).bit_count() or 6
        volume = bool(caps2 & 0x200000)  # DDSCAPS2_VOLUME
    if not block_bytes and not bpp:
        return None

    w, h = max(1, width), max(1, height)
    d = max(1, depth) if volume else 1
    mip_sizes: list[int] = []
    for _ in range(mips):
        if block_bytes:
            size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block_bytes
        else:
            size = ((w * bpp + 7) // 8) * h
        mip_sizes.append(size * d)
        w, h, d = max(1, w // 2), max(1, h // 2), max(1, d // 2)
    return header_size, mip_sizes, faces * arrays


def dlc_copy_tables(game_dir: Path | str, stem: str
                    ) -> list[tuple[str, bytes, bytes]]:
    """Every DLC copy of table ``stem`` under ``game_dir/dlc`` as
    ``(dlc name, body, header)``, decoded from its live archive (the app
    never changes anything under ``dlc/``). A copy that is listed but
    can't be read raises, so nothing is routed to it unchecked."""
    out: list[tuple[str, bytes, bytes]] = []
    dlc_root = Path(game_dir) / "dlc"
    if not dlc_root.is_dir():
        return out
    for dlc_dir in sorted(p for p in dlc_root.iterdir() if p.is_dir()):
        pamt = dlc_dir / "0008" / "0.pamt"
        if not pamt.is_file():
            continue
        name = dlc_dir.name.lower()
        ents = parse_pamt(str(pamt), paz_dir=str(pamt.parent),
                          full_paths=True)
        by_fn = {e.path.rsplit("/", 1)[-1].lower(): e for e in ents}
        be = by_fn.get(f"{stem}.{name}.staticinfobody")
        he = by_fn.get(f"{stem}.{name}.staticinfoheader")
        if be is None or he is None:
            continue
        out.append((name, _extract_from_paz(be), _extract_from_paz(he)))
    return out
