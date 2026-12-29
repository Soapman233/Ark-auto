"""Read-only local recording inventory. No decoder, model, device or network access."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack, contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import sys

if __package__:
    from .desktop_supply_review import pin, regular
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from desktop_supply_review import pin, regular


VIDEO = frozenset(".mp4 .m4v .mov .avi .mkv .webm .flv .ts .m2ts .wmv .mpg .mpeg .3gp .rmvb".split())
PARTS = (".part", ".partial", ".tmp", ".temp", ".crdownload", ".aria2", ".download",
         ".downloading", ".m4s", ".ytdl", ".bc!", ".xltd")
STATES = ("known", "duplicate", "pending", "unverified", "rejected")
NOTICE = "仅本地查重。未匹配的文件仍需确认授权、内容和完整性。私有索引包含路径和完整摘要，请勿上传。"


def local(value):
    raw = os.fspath(value)
    path = Path(raw)
    if (not raw or raw.startswith(("//", "\\")) or ".." in path.parts
            or path.drive and not path.is_absolute()):
        raise ValueError
    path = path.absolute()
    if os.name == "nt":
        import ctypes
        reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())
        if (not re.fullmatch("[A-Za-z]:", path.drive) or
                any(":" in p or p.endswith((".", " ")) or reserved(p) for p in path.parts[1:]) or
                ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
            raise ValueError
    return path


def parents(stack, path):
    for folder in reversed(path.parents):
        if folder != folder.parent:
            pin(stack, folder, True)


def identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise ValueError
    # Windows path and descriptor calls can disagree on deprecated st_ctime.
    change = getattr(info, "st_birthtime_ns", None) if os.name == "nt" else info.st_ctime_ns
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, change)


def readonly(name, flags):
    return os.open(name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))


@contextmanager
def source(path, stamp):
    with ExitStack() as stack:
        # Parent directories are pinned by the caller. On Windows the guard
        # also denies writes and renames for the whole duration of the read.
        pin(stack, path, False)
        with open(path, "rb", buffering=0, opener=readonly) as handle:
            if identity(os.fstat(handle.fileno())) != stamp:
                raise ValueError
            yield handle
            if (handle.tell() != stamp[2] or identity(os.fstat(handle.fileno())) != stamp
                    or identity(regular(path)) != stamp):
                raise ValueError


def historical(data):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    doc = json.loads(data, object_pairs_hook=unique)
    entries = doc.get("sources") if isinstance(doc, dict) else None
    if not isinstance(entries, dict) or not entries:
        raise ValueError
    known = set()
    for record in entries.values():
        sha = record.get("sourceSha") if isinstance(record, dict) else None
        if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha) or sha in known:
            raise ValueError
        known.add(sha)
    return known


def stage(name):
    return name.endswith(PARTS) or ".part-frag" in name or Path(name).stem.endswith(PARTS)


def scan(folder, rows, staged=False):
    with ExitStack() as stack:
        pin(stack, folder, True)
        children = sorted(folder.iterdir(), key=lambda p:(p.name.casefold(), p.name))
        names = {p.name.casefold() for p in children}
        for path in children:
            name = path.name.casefold()
            row = {"path":str(path), "status":"rejected"}
            try:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError
                if stat.S_ISDIR(info.st_mode):
                    scan(path, rows, staged or stage(name) or name in {"tmp","temp","downloading"})
                    continue
                if not stage(name) and path.suffix.lower() not in VIDEO:
                    continue
                key = identity(info)
                if (staged or stage(name) or not info.st_size or
                        any(name + ext in names for ext in PARTS)):
                    row["status"] = "pending"
                else:
                    with source(path, key) as f:
                        sha = file_digest(f, "sha256").hexdigest()
                    row.update(stamp=key, sha256=sha)
            except (OSError, ValueError):
                # Never turn a failed or partial read into a new candidate.
                pass
            rows.append(row)


def classify(rows, known):
    seen = {}
    for i,row in enumerate(rows,1):
        row["id"] = f"v{i:04d}"
        key = row.pop("stamp", None)
        if key is None:
            continue
        # Recheck earlier files after the last digest, before assigning any
        # duplicate references. Never use a stale file as the representative.
        path = Path(row["path"])
        try:
            with ExitStack() as stack:
                parents(stack, path)
                if key != identity(regular(path)):
                    raise ValueError
        except (ValueError, OSError):
            row.pop("sha256")
            continue
        digest = row["sha256"]
        row["shaPrefix"] = digest[:12]
        if digest in seen:
            row.update(status="duplicate", duplicateOf=seen[digest])
        else:
            seen[digest] = row["id"]
            row["status"] = "known" if digest in known else "unverified"
    counts = Counter(r["status"] for r in rows)
    return dict(offline=True, canClick=False, notice=NOTICE, historicalSources=len(known),
                counts={k:counts[k] for k in STATES}, rows=rows)


def inventory(directory, recipe, *, local_index=None):
    root, spec = local(directory), local(recipe)
    rows = []
    with ExitStack() as stack:
        parents(stack, root)
        parents(stack, spec)
        if local_index is not None:
            target = local(local_index)
            parents(stack, target)
            if target.exists() or target.is_symlink():
                raise FileExistsError
        stamp = identity(regular(spec))
        if not 0 < stamp[2] <= 2*1024*1024:
            raise ValueError
        with source(spec, stamp) as stream:
            known = historical(stream.read(stamp[2]+1))
            scan(root, rows)
            report = classify(rows, known)
        if local_index is not None:
            data = (json.dumps(report, indent=2, ensure_ascii=True)+"\n").encode("ascii")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os,"O_BINARY",0)
            with os.fdopen(os.open(target,flags,0o600), "wb") as f:
                f.write(data)
    public = ("id", "status", "shaPrefix", "duplicateOf")
    return {**report, "rows":[{key:r[key] for key in public if key in r} for r in rows]}


def main():
    parser = ArgumentParser(description="离线查重，默认仅显示匿名编号与摘要前缀。")
    parser.add_argument("directory", metavar="DIRECTORY")
    parser.add_argument("recipe", metavar="RECIPE")
    parser.add_argument("--local-index", metavar="FILE", help="新建包含本地路径和完整摘要的私有 JSON 文件")
    args = parser.parse_args()
    try:
        result = inventory(args.directory, args.recipe, local_index=args.local_index)
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(offline=True, canClick=False, notice=NOTICE,
              error="请检查本地目录、历史清单和索引位置。拒绝链接与覆盖现有文件。"),ensure_ascii=False))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
