"""Embed Heliu's ICO in a verified Electron build using Windows resource APIs."""
import ctypes as c
from pathlib import Path
import struct
import tempfile
from zipfile import ZipFile


# The pinned win32-x64 Electron archive has one English group at index zero.
RT_ICON, RT_GROUP_ICON, GROUP_ID, LANG = 3, 14, 1, 1033
kernel = c.WinDLL("kernel32", use_last_error=True)
ptr, word, dword = c.c_void_p, c.c_ushort, c.c_uint32


def _api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


_load = _api("LoadLibraryExW", ptr, c.c_wchar_p, ptr, dword)
_free = _api("FreeLibrary", c.c_int, ptr)
_find = _api("FindResourceExW", ptr, ptr, ptr, ptr, word)
_size = _api("SizeofResource", dword, ptr, ptr)
_read = _api("LoadResource", ptr, ptr, ptr)
_lock = _api("LockResource", ptr, ptr)
_begin = _api("BeginUpdateResourceW", ptr, c.c_wchar_p, c.c_int)
_update = _api("UpdateResourceW", c.c_int, ptr, ptr, ptr, word, ptr, dword)
_end = _api("EndUpdateResourceW", c.c_int, ptr, c.c_int)


def _check(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


def _resources(ico):
    """Translate ICO file offsets to RT_ICON resource identifiers."""
    if len(ico) < 6 or ico[:4] != b"\0\0\1\0":
        raise ValueError("Invalid ICO header")
    count = int.from_bytes(ico[4:6], "little")
    start = 6 + 16 * count
    if not count or start > len(ico):
        raise ValueError("Invalid ICO directory")
    group, images = bytearray(ico[:6]), {}
    for i in range(count):
        entry = 6 + 16 * i
        size, offset = struct.unpack_from("<II", ico, entry + 8)
        if not size or offset < start or offset + size > len(ico):
            raise ValueError("Invalid ICO image")
        images[(RT_ICON, i + 1)] = ico[offset:offset + size]
        group.extend(ico[entry:entry + 12] + struct.pack("<H", i + 1))
    return {(RT_GROUP_ICON, GROUP_ID): bytes(group), **images}


def _resource(module, kind, name):
    entry = _check(_find(module, kind, name, LANG))
    size = _check(_size(module, entry))
    data = _check(_lock(_check(_read(module, entry))))
    return c.string_at(data, size)


def icon_matches(exe, ico):
    # LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE never runs the app.
    module = _check(_load(str(exe), None, 0x22))
    try:
        return all(_resource(module, *key) == data for key, data in _resources(ico).items())
    finally:
        _free(module)


def _embed(exe, ico):
    # Never silently invalidate Authenticode if the upstream build changes.
    with exe.open("rb") as stream:
        stream.seek(0x3c)
        pe, = struct.unpack("<I", stream.read(4))
        stream.seek(pe)
        if stream.read(4) != b"PE\0\0":
            raise ValueError("Invalid Electron PE")
        stream.seek(pe + 24)
        if stream.read(2) != b"\x0b\x02":
            raise ValueError("Expected PE32+")
        stream.seek(pe + 24 + 112 + 4 * 8)  # PE32+ security directory
        if stream.read(8) != bytes(8):
            raise ValueError("Signed Electron binary. Embed icons before signing the release.")
    resources = _resources(ico)
    handle = _check(_begin(str(exe), False))
    try:
        for (kind, name), data in resources.items():
            _check(_update(handle, kind, name, LANG, data, len(data)))
    except BaseException:
        _end(handle, True)
        raise
    _check(_end(handle, False))
    if not icon_matches(exe, ico):
        raise RuntimeError("Windows icon verification failed")


def install_executable(archive, exe, ico):
    """Only patch a temporary copy from the SHA-256 checked runtime archive."""
    with tempfile.TemporaryDirectory(dir=exe.parent) as tmp:
        with ZipFile(archive) as package:
            candidate = Path(package.extract("electron.exe", tmp))
        _embed(candidate, ico)
        try:
            candidate.replace(exe)
        except PermissionError as exc:
            raise PermissionError("无法更新 Heliu.exe，请先退出正在运行的合流，再重试。") from exc
