"""Remove an owned directory without changing its linked inputs."""

import os
import shutil
import stat


def _owner_access(name, parent=None):
    """Pin a Linux directory before restoring access, including for mode 000."""
    try:
        fd = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except NotADirectoryError:
        return  # fwalk also lists symbolic links to directories.
    try:
        mode = stat.S_IMODE(os.fstat(fd).st_mode)
        if mode & 0o700 != 0o700:
            # O_PATH works without read access but cannot itself be used by fchmod.
            os.chmod(f"/proc/self/fd/{fd}", mode | 0o700)
    finally:
        os.close(fd)


def remove_directory(path):
    if not shutil.rmtree.avoids_symlink_attacks:
        raise OSError("Private cleanup requires directory-relative operations")
    try:
        shutil.rmtree(path)
    except PermissionError:
        # Frozen inputs can live in read-only directories. Never chmod files or links.
        _owner_access(path)
        for _, dirs, _, fd in os.fwalk(path, follow_symlinks=False):
            for name in dirs:
                _owner_access(name, fd)
        shutil.rmtree(path)
