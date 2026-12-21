"""Keep only the four Ocelot profile exports used by the SDK host."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys


def uint(stream):
    result = 0
    for shift in range(0, 35, 7):
        byte = stream.read(1)[0]
        result |= (byte & 127) << shift
        if byte < 128:
            return result
    raise ValueError("invalid wasm integer")


def package(raw):
    stream = BytesIO(raw)
    out = bytearray(stream.read(8))
    if out != b"\0asm\x01\0\0\0":
        raise ValueError("expected a WebAssembly module")
    # Wasmtime enumerates every export per instance. Skip wasm-bindgen's
    # browser descriptors without changing indices, imports or instructions.
    while stream.tell() < len(raw):
        start = stream.tell()
        section = stream.read(1)[0]
        size = uint(stream)
        end = stream.tell() + size
        if section != 7:
            out.extend(raw[start:end])
            stream.seek(end)
            continue
        wanted = {b"memory", b"reserve", b"run", b"output_len"}
        exports = bytearray([len(wanted)])
        for _ in range(uint(stream)):
            begin = stream.tell()
            name = stream.read(uint(stream))
            stream.read(1)
            uint(stream)
            if name in wanted:
                exports.extend(raw[begin : stream.tell()])
                wanted.remove(name)
        if wanted or stream.tell() != end or len(exports) >= 128:
            raise ValueError("unexpected profile ABI")
        out.extend(bytes([7, len(exports)]) + exports)
    return out


if __name__ == "__main__":
    data = package(Path(sys.argv[1]).read_bytes())
    Path(sys.argv[2]).write_bytes(data)
    print(hashlib.sha256(data).hexdigest())
