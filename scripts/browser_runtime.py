"""Ship the offline delivery verifier with Electron, including upstream licenses."""
from pathlib import Path
import tarfile
import tempfile

CORE = ("https://registry.npmjs.org/playwright-core/-/playwright-core-1.65.0.tgz",
        "315247c55a793ca760b2f05bdcee0e6a53fd65b1f22d1d3de8323c8c9395add3")


def sync_browser_runtime(backend):
    if __package__:
        from .build_desktop import checked
    else:
        from build_desktop import checked
    expected = set()

    def install(path, data):
        if path.is_symlink() or not path.resolve().is_relative_to(backend.resolve()):
            raise ValueError("Unexpected browser asset")
        expected.add(path)
        if path.is_file() and path.read_bytes() == data:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            output.write(data)
        Path(output.name).replace(path)

    for name in ("verify_delivery_browser.cjs", "verify_finance_ui.cjs", "verify_resource_ui.cjs", "verify_registry_ui.cjs", "verify_exchange_ui.cjs"):
        script = Path(__file__).with_name(name)
        install(backend / "scripts" / script.name, script.read_bytes())
    with tarfile.open(checked(CORE, None), "r:gz") as archive:
        for entry in archive:
            if entry.isdir():
                continue
            if not entry.isfile() or not entry.name.startswith("package/") or ".." in entry.name.split("/"):
                raise ValueError("Invalid Playwright asset")
            dest = backend / "scripts/node_modules/playwright-core" / entry.name[8:]
            install(dest, archive.extractfile(entry).read())
    return expected
