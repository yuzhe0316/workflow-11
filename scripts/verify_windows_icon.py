"""Check Windows shell icons without launching Electron, installing or downloading anything."""
import argparse
import ctypes as c
from pathlib import Path
import tempfile

if __package__:
    from . import build_desktop as build, windows_icon
else:
    import build_desktop as build
    import windows_icon


class IconInfo(c.Structure):
    _fields_ = [("icon", c.c_int), ("x", c.c_uint), ("y", c.c_uint),
                ("mask", c.c_void_p), ("color", c.c_void_p)]


def shell_pixels(path, size):
    """Ask Windows to extract the first icon as seen by Explorer, then read its bitmap."""
    user, gdi = c.windll.user32, c.windll.gdi32
    handle, info = c.c_void_p(), IconInfo()
    count = user.PrivateExtractIconsW(str(path), 0, size, size, c.byref(handle), None, 1, 0)
    if count != 1 or not handle.value:
        raise RuntimeError(f"Cannot extract {size}px icon from {path}")
    try:
        if not user.GetIconInfo(handle, c.byref(info)) or not info.color:
            raise RuntimeError(f"Cannot decode {size}px icon from {path}")
        pixels = c.create_string_buffer(size * size * 4)
        if gdi.GetBitmapBits(c.c_void_p(info.color), len(pixels), pixels) != len(pixels):
            raise RuntimeError(f"Invalid bitmap at {size}px in {path}")
        return pixels.raw
    finally:
        for bitmap in (info.mask, info.color):
            if bitmap:
                gdi.DeleteObject(c.c_void_p(bitmap))
        user.DestroyIcon(handle)


def verify(exe, icon):
    ico = icon.read_bytes()
    if not windows_icon.icon_matches(exe, ico):
        raise RuntimeError("Embedded resources do not match the ICO")
    sizes = [ico[6 + 16 * i] or 256 for i in range(int.from_bytes(ico[4:6], "little"))]
    for size in sizes:
        pixels = shell_pixels(exe, size)
        if not any(pixels[3::4]) or pixels != shell_pixels(icon, size):
            raise RuntimeError(f"Windows selected a different or empty icon at {size}px")
    print("OK: embedded resources and Windows shell pixels", sizes)


def verify_window(hwnd, icon):
    """Read the actual large and small window HICON handles without changing the window."""
    user, gdi = c.windll.user32, c.windll.gdi32
    for kind in (0, 1):
        handle, info = c.c_size_t(), IconInfo()
        if not user.SendMessageTimeoutW(c.c_void_p(hwnd), 0x7F, kind, 0, 2, 3000, c.byref(handle)):
            raise RuntimeError("Window did not respond to WM_GETICON")
        if not handle.value or not user.GetIconInfo(c.c_void_p(handle.value), c.byref(info)):
            raise RuntimeError("The window is missing an explicit icon")
        try:
            bitmap = (c.c_int * 8)()
            if not gdi.GetObjectW(c.c_void_p(info.color), c.sizeof(bitmap), bitmap):
                raise RuntimeError("Cannot inspect the window bitmap")
            width, height = bitmap[1], bitmap[2]
            if not 16 <= width <= 512 or width != height:
                raise RuntimeError("Unexpected icon dimensions")
            size = width * height * 4
            pixels = c.create_string_buffer(size)
            if gdi.GetBitmapBits(c.c_void_p(info.color), size, pixels) != size:
                raise RuntimeError("Cannot read running icon pixels")
            reference = shell_pixels(icon, width)
            error = sum(abs(x-y) for x,y in zip(pixels.raw, reference)) / size
            # Windows and Chromium use different filters for small sizes.
            if error > 20:
                raise RuntimeError(f"Window uses a different icon ({width}px, mean channel error {error:.1f})")
            print(f"OK: running window icon {width}px, mean channel error {error:.1f}/255")
        finally:
            for item in (info.mask, info.color):
                if item:
                    gdi.DeleteObject(c.c_void_p(item))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, help="Inspect an existing build read-only")
    parser.add_argument("--window", type=int, help="Verify the icon of a running Heliu window")
    args = parser.parse_args()
    icon = build.ROOT / "desktop/heliu.ico"
    if args.window:
        verify_window(args.window, icon)
        return
    if args.app_dir:
        folder = args.app_dir.resolve()
        if (folder / "resources/app/heliu.ico").read_bytes() != icon.read_bytes():
            raise RuntimeError("The bundled window icon is out of date")
        verify(folder / "Heliu.exe", icon)
        return
    archive = build.checked(build.ELECTRON, build.CACHE / build.ELECTRON[0].split("/")[-1])
    with tempfile.TemporaryDirectory(prefix="合流 icon-") as tmp:
        exe = Path(tmp) / "Heliu.exe"
        windows_icon.install_executable(archive, exe, icon.read_bytes())
        verify(exe, icon)


if __name__ == "__main__":
    main()
