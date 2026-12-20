"""Atomic protected files; Windows DPAPI, POSIX owner-only files, process locks."""

import copy
import json
import os
from contextlib import contextmanager
from pathlib import Path
import tempfile

from filelock import FileLock, Timeout

_IO_ERRORS = (OSError, ValueError, TypeError, KeyError, Timeout, ImportError)
if os.name == "nt":
    try:
        import pywintypes
        _IO_ERRORS += (pywintypes.error,)
    except ImportError:
        pass

from multi_ai_studio.chatgpt.errors import ChatGPTError


class CredentialVault:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.path = self.directory / "credentials.bin"

    def _prepare(self):
        if self.directory.is_symlink() or self.path.is_symlink():
            raise ChatGPTError("chatgpt_storage_unavailable", 503)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != "nt":
            info = self.directory.stat()
            if info.st_uid != os.getuid():
                raise ChatGPTError("chatgpt_storage_unavailable", 503)
            self.directory.chmod(0o700)

    @staticmethod
    def _encode(data: bytes) -> bytes:
        if os.name == "nt":
            import win32crypt
            return b"STUDIO-DPAPI-1\n" + win32crypt.CryptProtectData(
                data, "multi-ai-studio ChatGPT", None, None, None, 1)
        return b"STUDIO-POSIX-1\n" + data

    @staticmethod
    def _decode(data: bytes) -> bytes:
        if os.name == "nt":
            import win32crypt
            if not data.startswith(b"STUDIO-DPAPI-1\n"):
                raise ValueError
            return win32crypt.CryptUnprotectData(data.split(b"\n", 1)[1], None, None, None, 1)[1]
        if not data.startswith(b"STUDIO-POSIX-1\n"):
            raise ValueError
        return data.split(b"\n", 1)[1]

    def _read(self):
        if not self.path.exists():
            return {"version": 1, "host_id": None, "active_id": None, "epoch": 0, "accounts": {}}
        if self.path.stat().st_size > 4_000_000:
            raise ValueError
        if os.name != "nt":
            if self.path.stat().st_uid != os.getuid():
                raise ValueError
            self.path.chmod(0o600)
        data = json.loads(self._decode(self.path.read_bytes()))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("accounts"), dict):
            raise ValueError
        return data

    def _write(self, data):
        payload = self._encode(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        descriptor, name = tempfile.mkstemp(prefix=".credentials-", dir=self.directory)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
            temporary.chmod(0o600)
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()

    @contextmanager
    def locked(self):
        try:
            self._prepare()
            with FileLock(self.directory / ".credentials.lock", timeout=35):
                data = self._read()
                previous = copy.deepcopy(data)
                yield data
                if data != previous:
                    self._write(data)
        except ChatGPTError:
            raise
        except _IO_ERRORS:
            raise ChatGPTError("chatgpt_storage_unavailable", 503) from None
