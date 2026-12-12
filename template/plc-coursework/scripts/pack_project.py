"""将一题的干净交付目录打包，使用 Python 3.9+ 标准库。"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


def digest(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def pack(source, target, replace):
    source, target = source.resolve(), target.resolve()
    if not source.is_dir() or target.suffix.lower() != ".zip" or source in target.parents:
        raise ValueError("请选择存在的一题交付目录，并将目标 ZIP 放在该目录之外。")
    if target.exists() and not replace:
        raise ValueError("目标 ZIP 已存在；若要更新，请显式使用 --replace。")
    paths = sorted(source.rglob("*"))
    for p in paths:
        if p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()) or source not in p.resolve().parents:
            raise ValueError(f"请先把链接指向的资料复制到交付目录：{p.name}")
    files = {p.relative_to(source).as_posix(): p for p in paths if p.is_file() and not p.name.startswith("~$")}
    files.pop("SHA256SUMS.txt", None)
    projects = [p for p in files.values() if re.fullmatch(r"\.ap\d+", p.suffix.lower())]
    archives = [p for p in files.values() if re.fullmatch(r"\.zap\d+", p.suffix.lower())]
    if len(projects) != 1 or len(archives) != 1 or projects[0].suffix.lower()[3:] != archives[0].suffix.lower()[4:]:
        raise ValueError("每题每版准备一份 .ap 工程和一份同版 .zap 归档。")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(fd)
    try:
        checks = {}
        with ZipFile(temp, "w", ZIP_DEFLATED) as z:
            for name, path in files.items():
                with path.open("rb") as f:
                    checks[name] = digest(f)
                z.write(path, name)
            z.writestr("SHA256SUMS.txt", "".join(f"{value}  {name}\n" for name, value in checks.items()))
        with ZipFile(temp) as z:
            if z.testzip() is not None:
                raise ValueError("ZIP 完整性检验失败。")
            for name, expected in checks.items():
                with z.open(name) as f:
                    if digest(f) != expected:
                        raise ValueError(f"文件指纹不一致：{name}")
        if replace:
            os.replace(temp, target)
        elif os.name == "nt":
            os.rename(temp, target)
        else:
            os.link(temp, target)
        print(f"已校验 {len(files)} 个文件：{target}")
    finally:
        Path(temp).unlink(missing_ok=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="已准备好且已关闭工程的一题交付目录")
    cli.add_argument("target", type=Path, help="目标 ZIP 文件")
    cli.add_argument("--replace", action="store_true", help="成功校验后替换已有 ZIP")
    args = cli.parse_args()
    try:
        pack(args.source, args.target, args.replace)
    except (ValueError, OSError) as exc:
        cli.exit(1, f"{exc}\n")
