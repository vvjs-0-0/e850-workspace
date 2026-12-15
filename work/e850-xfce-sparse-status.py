import io
import struct
from bisect import bisect_right
from pathlib import Path

from dissect.extfs import ExtFS


class SparseImage(io.RawIOBase):
    def __init__(self, file):
        self.file = file
        magic, major, _, header, chunk_header, block, blocks, chunks, _ = struct.unpack(
            '<IHHHHIIII', file.read(28)
        )
        assert (magic, major) == (0xED26FF3A, 1)
        self.size = block * blocks
        self.position = 0
        self.starts = []
        self.chunks = []
        offset = 0
        file.seek(header)
        for _ in range(chunks):
            kind, _, length, encoded = struct.unpack('<HHII', file.read(12))
            file.seek(chunk_header - 12, 1)
            payload = file.tell()
            end = offset + length * block
            if kind != 0xCAC4:
                assert kind in (0xCAC1, 0xCAC2, 0xCAC3) and length > 0
                self.starts.append(offset)
                pattern = file.read(4) if kind == 0xCAC2 else bytes(4)
                self.chunks.append((end, kind, payload, pattern))
                offset = end
            file.seek(payload + encoded - chunk_header)
        assert offset == self.size

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = (0, self.position, self.size)[whence] + offset
        return self.position

    def read(self, size=-1):
        end = min(self.size, self.position + size) if size >= 0 else self.size
        result = bytearray()
        while self.position < end:
            index = bisect_right(self.starts, self.position) - 1
            chunk_end, kind, payload, pattern = self.chunks[index]
            offset = self.position - self.starts[index]
            size = min(end, chunk_end) - self.position
            if kind == 0xCAC1:
                self.file.seek(payload + offset)
                data = self.file.read(size)
                assert len(data) == size
                result.extend(data)
            else:
                start = offset % 4
                result.extend((pattern * ((size + start + 3) // 4))[start:start + size])
            self.position += size
        return bytes(result)


image = Path('outputs/e850-linux-kit/images/rootfs-bookworm-lk32-candidate.simg')
with image.open('rb') as file:
    fs = ExtFS(SparseImage(file))
    status = fs.get('/var/lib/dpkg/status').open().read()
    assert b'Package: libc6\n' in status and b'Architecture: arm64\n' in status
    Path('work/e850-xfce-rootfs-status').write_bytes(status)
    print(f'Extracted original board package status ({len(status)} bytes).')
