"""Store rendered images on disk and remove the oldest ones if there are too many."""
import hashlib
import os
import tempfile
import threading


class ImageCache(object):
    def __init__(self, directory: str, max_bytes: int):
        self.directory = directory
        self.max_bytes = max_bytes
        self.lock = threading.Lock()
        os.makedirs(directory, exist_ok=True)
        self.size = sum(size for _, size, _ in self._list_files())

    def _list_files(self) -> list:
        """Return last use, size and path of all images."""
        files = []
        for folder, _, names in os.walk(self.directory):
            for name in names:
                if name.endswith('.png'):
                    path = os.path.join(folder, name)
                    try:
                        stat = os.stat(path)
                    except FileNotFoundError:
                        # removed by another process
                        continue
                    files.append((stat.st_mtime_ns, stat.st_size, path))
        return files

    def _get_path(self, key: str) -> str:
        name = hashlib.sha256(key.encode()).hexdigest()
        return os.path.join(self.directory, name[:2], name + '.png')

    def get(self, key: str):
        """Return the image or None."""
        path = self._get_path(key)
        try:
            with open(path, 'rb') as fh:
                data = fh.read()
            # remember the last use
            os.utime(path)
            return data
        except FileNotFoundError:
            return None

    def put(self, key: str, data: bytes):
        path = self._get_path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # write to a temporary file first, others must not read half of an image
        fd, temporary = tempfile.mkstemp(dir=self.directory)
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(data)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise
        with self.lock:
            self.size += len(data)
            if self.size > self.max_bytes:
                self._shrink()

    def _shrink(self):
        """Remove the images which have not been used for the longest time."""
        files = sorted(self._list_files())
        self.size = sum(size for _, size, _ in files)
        for _, size, path in files:
            # leave some space, so this is not needed for each new image
            if self.size <= self.max_bytes * 0.9:
                break
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            self.size -= size
