from __future__ import annotations

import sys
from pathlib import Path


def _read_sub_blocks(data: bytes, offset: int) -> tuple[bytes, int]:
    chunks: list[bytes] = []
    while True:
        if offset >= len(data):
            raise ValueError("truncated GIF sub-block stream")
        size = data[offset]
        offset += 1
        if size == 0:
            return b"".join(chunks), offset
        end = offset + size
        if end > len(data):
            raise ValueError("truncated GIF data sub-block")
        chunks.append(data[offset:end])
        offset = end


def _decode_lzw(data: bytes, minimum_code_size: int, expected_pixels: int) -> int:
    if not 2 <= minimum_code_size <= 8:
        raise ValueError(f"invalid LZW minimum code size: {minimum_code_size}")

    clear = 1 << minimum_code_size
    end = clear + 1
    code_size = minimum_code_size + 1
    next_code = end + 1
    table: list[bytes | None] = []

    def reset() -> None:
        nonlocal table, code_size, next_code
        table = [bytes([value]) for value in range(clear)] + [None, None]
        code_size = minimum_code_size + 1
        next_code = end + 1

    bit_offset = 0

    def read_code() -> int | None:
        nonlocal bit_offset
        if bit_offset + code_size > len(data) * 8:
            return None
        value = 0
        for bit in range(code_size):
            byte_index = (bit_offset + bit) // 8
            bit_index = (bit_offset + bit) % 8
            value |= ((data[byte_index] >> bit_index) & 1) << bit
        bit_offset += code_size
        return value

    reset()
    previous: bytes | None = None
    decoded = 0
    saw_end = False

    while (code := read_code()) is not None:
        if code == clear:
            reset()
            previous = None
            continue
        if code == end:
            saw_end = True
            break

        if code < len(table) and table[code] is not None:
            entry = table[code]
        elif code == next_code and previous is not None:
            entry = previous + previous[:1]
        else:
            raise ValueError(f"invalid GIF LZW code: {code}")

        decoded += len(entry)
        if decoded > expected_pixels:
            raise ValueError("GIF frame decodes to more pixels than its dimensions")

        if previous is not None and next_code < 4096:
            table.append(previous + entry[:1])
            next_code += 1
            if next_code == (1 << code_size) and code_size < 12:
                code_size += 1

        previous = entry

    if not saw_end:
        raise ValueError("GIF image data has no LZW end code")
    if decoded != expected_pixels:
        raise ValueError(f"GIF frame has {decoded} pixels; expected {expected_pixels}")
    return decoded


def validate(path: Path) -> int:
    data = path.read_bytes()
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("invalid GIF signature")
    if len(data) < 13:
        raise ValueError("truncated GIF header")

    width = int.from_bytes(data[6:8], "little")
    height = int.from_bytes(data[8:10], "little")
    packed = data[10]
    offset = 13

    if width < 640 or height < 360:
        raise ValueError(f"GIF canvas is too small: {width}x{height}; expected at least 640x360")
    if packed & 0x80:
        offset += 3 * (1 << ((packed & 0x07) + 1))

    frames = 0
    saw_trailer = False

    while offset < len(data):
        marker = data[offset]
        offset += 1

        if marker == 0x3B:
            saw_trailer = True
            break

        if marker == 0x21:
            if offset >= len(data):
                raise ValueError("truncated GIF extension")
            offset += 1
            _, offset = _read_sub_blocks(data, offset)
            continue

        if marker != 0x2C:
            raise ValueError(f"unexpected GIF block marker: 0x{marker:02x}")
        if offset + 9 > len(data):
            raise ValueError("truncated GIF image descriptor")

        frame_width = int.from_bytes(data[offset + 4 : offset + 6], "little")
        frame_height = int.from_bytes(data[offset + 6 : offset + 8], "little")
        frame_packed = data[offset + 8]
        offset += 9

        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("GIF frame dimensions must be positive")
        if frame_packed & 0x80:
            offset += 3 * (1 << ((frame_packed & 0x07) + 1))
        if offset >= len(data):
            raise ValueError("missing GIF LZW minimum code size")

        minimum_code_size = data[offset]
        offset += 1
        compressed, offset = _read_sub_blocks(data, offset)
        _decode_lzw(compressed, minimum_code_size, frame_width * frame_height)
        frames += 1

    if not saw_trailer:
        raise ValueError("GIF trailer is missing")
    if offset != len(data):
        raise ValueError("unexpected bytes after GIF trailer")
    if frames < 8:
        raise ValueError(f"expected at least 8 animation frames, found {frames}")

    print(f"{path}: valid GIF89a · {width}x{height} · {frames} frames")
    return frames


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: python scripts/validate_gif.py FILE [FILE ...]")
    try:
        total = sum(validate(Path(argument)) for argument in sys.argv[1:])
    except (OSError, ValueError) as error:
        raise SystemExit(f"GIF validation failed: {error}") from error
    print(f"Validated {len(sys.argv) - 1} animated GIF asset(s), {total} frame(s) total.")
