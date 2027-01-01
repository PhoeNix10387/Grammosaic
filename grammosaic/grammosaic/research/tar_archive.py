"""Index a forward TAR stream without extracting names or buffering the expanded archive."""

import io
import tarfile
from dataclasses import dataclass

from grammosaic.errors import InvalidInputError

_BLOCK = tarfile.BLOCKSIZE
_EXTENSIONS = {tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME}
_MAX_HEADERS = 8 << 20
_MAX_MEMBER_HEADERS = 64 << 10
_MAX_PADDING = 1 << 20


@dataclass(frozen=True, slots=True)
class Member:
    """Only retain the location and effective size after processing extended headers."""

    offset: int
    file_size: int
    directory: bool

    def is_dir(self):
        return self.directory

    def read(self, stream):
        stream.seek(self.offset)
        data = stream.read(self.file_size)
        if len(data) != self.file_size:
            raise InvalidInputError("TAR 内文件长度不符，请重新打包。")
        return data


def _header(stream, block):
    # tarfile consumes extension chains recursively, before returning a member.
    # Frame and bound the headers first, then let it resolve GNU and PAX names.
    headers = bytearray()
    for _ in range(4):
        info = tarfile.TarInfo.frombuf(block, "utf-8", "surrogateescape")
        if info.size < 0:
            raise InvalidInputError("TAR 内文件长度无效。")
        headers.extend(block)
        if info.type not in _EXTENSIONS:
            if info.type not in {tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE}:
                raise InvalidInputError("TAR 只能包含普通文件和目录，不能包含链接或特殊文件。")
            if len(headers) == _BLOCK:
                return info
            with tarfile.open(fileobj=io.BytesIO(headers), mode="r:") as tar:
                # Global comments and owner attributes need not be copied to every file.
                # Never let a global header override a member's path or data boundaries.
                if {"path", "linkpath", "size"}.intersection(tar.pax_headers):
                    raise InvalidInputError("TAR 全局扩展头不能更改路径或文件长度。")
                return tar.next()
        size = info.size + (-info.size % _BLOCK)
        if not size or len(headers) + size + _BLOCK > _MAX_MEMBER_HEADERS:
            raise InvalidInputError("TAR 扩展头过大或无效，请检查后重新打包。")
        extension = stream.read(size)
        if len(extension) != size or (
            info.type != tarfile.GNUTYPE_LONGNAME and b"GNU.sparse." in extension
        ):
            raise InvalidInputError("TAR 扩展头不完整或包含稀疏文件。")
        headers.extend(extension)
        block = stream.read(_BLOCK)
    raise InvalidInputError("TAR 连续扩展头过多，请重新打包。")


def index(stream):
    """The caller checks each size against project limits before resuming this iterator."""
    headers = 0
    while (block := stream.read(_BLOCK)) != bytes(_BLOCK):
        start = stream.tell() - _BLOCK
        info = _header(stream, block)
        headers += stream.tell() - start
        if headers > _MAX_HEADERS:
            raise InvalidInputError("TAR 元数据过大，请重新打包。")
        if info.linkname or "SCHILY.filetype" in info.pax_headers:
            raise InvalidInputError("TAR 不能包含链接或特殊文件。")
        size = info.pax_headers.get("size")
        if size is not None and (
            not size.isascii() or not size.isdecimal() or int(size) != info.size
        ):
            raise InvalidInputError("TAR 扩展头中的文件长度无效。")
        if info.size < 0 or (info.isdir() and info.size):
            raise InvalidInputError("TAR 文件或目录项长度无效。")
        yield info.name, Member(stream.tell(), info.size, info.isdir())
        stream.seek(info.size + (-info.size % _BLOCK), io.SEEK_CUR)

    # Require both end blocks, only bounded zero padding and a valid gzip trailer.
    tail = stream.read(_MAX_PADDING + 1)
    if not _BLOCK <= len(tail) <= _MAX_PADDING or len(tail) % _BLOCK or any(tail):
        raise InvalidInputError("TAR 结尾不完整、填充过多或含额外内容，请重新打包。")
