"""Bind each new delivery to an independent SQLite file without changing old receipts."""
import re


MARKER = "backend/instance.txt"
_SERVER = '''
def _delivery_database(override, marker=Path(__file__).resolve().with_name("instance.txt")):
    if override is not None:
        return override
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size != 13:
        raise ValueError("缺少有效的 backend/instance.txt，请重新解压交付包。")
    raw = marker.read_bytes()
    if not re.fullmatch(rb"wb-[0-9a-f]{10}", raw):
        raise ValueError("交付版本编号无效，请重新解压交付包。")
    # A standalone solution folder may omit the original ZIP manifest.
    solution = marker.parent.parent
    manifest = solution.parent / "MANIFEST.sha256"
    suffix = ".sqlite3"
    if solution.name == "solution" and manifest.is_file():
        from hashlib import sha256
        entry = "  solution/backend/instance.txt"
        rows = manifest.read_text(encoding="utf8").splitlines()
        if [line for line in rows if line.endswith(entry)] != [sha256(raw).hexdigest() + entry]:
            raise ValueError("交付版本编号与原包清单不符，请重新解压交付包。")
        if any(line.endswith("  PREVIEW.md") for line in rows):
            suffix = "-preview.sqlite3"
    return Path.home() / ".heliu" / "deliveries" / (raw.decode("ascii") + suffix)


'''

# Exercise the actual default resolver under a temporary home, without opening
# a personal database. The existing restart test separately exercises --db.
_CHECK = '''
        from runpy import run_path
        from unittest.mock import patch
        resolve = run_path(str(SERVER))["_delivery_database"]
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)):
            root = Path(folder)
            original = SERVER.with_name("instance.txt").read_text(encoding="ascii")
            directory = root / ".heliu" / "deliveries"
            preview = (SERVER.resolve().parents[2] / "PREVIEW.md").is_file()
            self.assertEqual(resolve(None), directory / (original + ("-preview.sqlite3" if preview else ".sqlite3")))
            marker = root / "solution" / "backend" / "instance.txt"
            marker.parent.mkdir(parents=True)
            explicit = root / "manual.sqlite3"
            self.assertEqual(resolve(explicit, marker), explicit)
            with self.assertRaises(ValueError):
                resolve(None, marker)
            marker.write_bytes(b"../wrong-path")
            with self.assertRaises(ValueError):
                resolve(None, marker)
            marker.write_bytes(b"wb-0000000001")
            first = resolve(None, marker)
            self.assertEqual(first, directory / "wb-0000000001.sqlite3")
            marker.write_bytes(b"wb-0000000002")
            self.assertNotEqual(first, resolve(None, marker))
            marker.write_bytes(b"wb-0000000001")
            self.assertEqual(first, resolve(None, marker))
            (root / "MANIFEST.sha256").write_text("0" * 64 + "  solution/backend/instance.txt", encoding="ascii")
            with self.assertRaises(ValueError):
                resolve(None, marker)
'''


def _replace(text, before, after):
    if text.count(before) != 1:
        raise ValueError("本地模板的数据库配置位置已变化，停止装配。")
    return text.replace(before, after)


def _enabled(state):
    if "storage_schema" not in state:
        return False
    if (type(state["storage_schema"]) is not int or state["storage_schema"] != 1
            or state.get("variant") not in ("resource", "rest", "finance")
            or not isinstance(state.get("id"), str) or not re.fullmatch(r"wb-[0-9a-f]{10}", state["id"])):
        raise ValueError("缺少有效的交付版本或存储规则，停止装配。")
    return True


def bind(state, files):
    if not _enabled(state):
        return files
    server = files["backend/server.py"]
    checks = files["backend/checks.py"]
    footer = 'if __name__ == "__main__":'
    server = _replace(server, footer, _SERVER + footer)
    arg = 'parser.add_argument("--db", type=Path, help="默认使用当前交付版本的独立数据库")'
    if state["variant"] == "finance":
        server = _replace(server, 'parser.add_argument("--db", type=Path, help="默认保存在 ~/.heliu/campus-finance.sqlite3")', arg)
        server = _replace(server, '(args.db or Path.home() / ".heliu" / "campus-finance.sqlite3")',
                          '_delivery_database(args.db)')
        test = "    def test_reopen_database(self):"
    elif (state.get("architecture") or {}).get("domain") in ("registry", "exchange"):
        server = _replace(server, 'parser.add_argument("--db", type=Path)', arg)
        server = _replace(server, '    args = parser.parse_args()', '    args = parser.parse_args()\n    args.db = _delivery_database(args.db)')
        test = "    def test_restart(self):"
    else:
        server = _replace(server,
            'parser.add_argument("--db", type=Path, default=Path.home() / ".heliu" / f"local-{FINGERPRINT[:12]}.sqlite3")',
            arg)
        server = _replace(server, '    initialize(args.db)', '    args.db = _delivery_database(args.db)\n    initialize(args.db)')
        test = "    def test_restart(self):"
    checks = _replace(checks, test, test + _CHECK)
    return {**files, "backend/server.py": server, "backend/checks.py": checks, MARKER: state["id"]}


def guide(state, text):
    if not _enabled(state):
        return text
    previous = ("数据库首次运行自动建立，默认保存在用户目录 .heliu/campus-finance.sqlite3。"
                if state["variant"] == "finance" else "默认数据库位于用户目录 .heliu 下，按产品配置区分。")
    return _replace(text, previous,
        "首次运行会在用户目录的 .heliu/deliveries/ 下创建当前版本的数据库，文件名为 backend/instance.txt 中的编号加 .sqlite3。"
        "请保留该编号文件。同一版本在同一用户下再次打开会使用原数据，其他项目和新版本各自独立，不会自动迁移旧记录。")
