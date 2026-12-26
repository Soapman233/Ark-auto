"""Build a local reading list. No fetching, training or policy integration."""
from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "training/skills"
NOTES = ROOT / "training/notes"
LOCAL_REPORTS = {"runs/desktop/assessment056/reverse-opening/README.md": "training/notes/reverse.md"}
OPERATIONS = SKILLS / "operations.json"
STYLES = ROOT / "client/data/styles.json"
VIDEO = re.compile(r"BV1[A-Za-z0-9]{9}(?![A-Za-z0-9])")
LINK = re.compile(r"\[([^\]\n]+)]\((https?://[^\s)]+)\)|" + VIDEO.pattern)
OLD, REVIEW, LIST = "旧季隔离", "已审阅", "仅索引"
LEGACY = re.compile(r"过季|旧版|早期版本|早于第三期|二期下|发布时为《盟约》|2025\s*年|2026\s*年\s*3\s*月")
INDEX = "标题、目录或未核实的引用"
REPLAYS = {"高层多盟约实测.md": "播放器定点抽查", "积木理论与卫戍协议运营.md": "分段画面和字幕复盘"}
TOPICS = {"court": "复奏", "leithanien": "莱塔尼亚", "victoria": "维多利亚",
          "meter": "倒转", "yan": "转炎", "vision": "远见经济"}


def relative(path):
    return path.relative_to(ROOT).as_posix()


def canonical(url, title):
    """One identity per episode or web page. Keep the original anchors on citations."""
    url = html.unescape(url)
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    host = parsed.hostname or ""
    bvid = VIDEO.search(parsed.path) if host in {"bilibili.com", "www.bilibili.com", "m.bilibili.com"} else None
    if bvid:
        part = re.search(r"第\s*(\d+)\s*集|\b[Pp](\d+)\b", title)
        number = int(query.get("p", [None])[0] or (part[1] or part[2] if part else 1))
        if number < 1:
            raise ValueError(url)
        target = f"https://www.bilibili.com/video/{bvid[0]}/"
        return target + (f"?p={number}" if number != 1 else ""), bvid[0], number
    # The old SquadPool lineup selector and the permalink name the same guide.
    if host == "squad-pool.com" and parsed.path == "/arknights-pacts" and "lu" in query:
        return f"https://squad-pool.com/arknights-pacts/lineup/{query['lu'][0]}", None, None
    return urlunsplit(parsed._replace(fragment="")), None, None


def classify(path, line, title, bvid, heading):
    """Require an explicit review in a known note. Never propagate a text review to a video."""
    if LEGACY.search(title) or (bvid and LEGACY.search(line)) or heading == "旧版参考":
        return OLD, "旧规则或早期卡池"
    if path.parent == NOTES:
        if not bvid:
            return REVIEW, "公开规则或图文整理"
        if re.search("仅标题|只出现在标题|简介只表达|仅介绍教学方向|原视频简介未给步骤", line):
            return LIST, INDEX
        if "简介" in line and "公开图文整理" not in line:
            return REVIEW, "作者简介"
    if bvid and path.name in REPLAYS:
        return REVIEW, REPLAYS[path.name]
    if path.name == "轮椅教程与多阵容训练.md":
        if bvid == "BV1QUkvzyEfs":
            return REVIEW, "核对作者简介"
        if not bvid and "文字" in title:
            return REVIEW, "公开文字复盘"
    if path.name == "自动搭阵与倒转-v0.5.6.md" and title in {"上游策略", "开跑预检"}:
        return REVIEW, "参考代码"
    return LIST, INDEX


def mentioned_parts(line):
    """Fill in explicit P2 or P2–P4 mentions only when one video is unambiguous."""
    videos = set(VIDEO.findall(line))
    if len(videos) != 1:
        return
    bvid = videos.pop()
    linked = {int(p) for p in re.findall(r"[?&]p=(\d+)", line)}
    for first, end in re.findall(r"\bP(\d+)(?:[–-]P(\d+))?\b", line):
        for part in range(int(first), int(end or first) + 1):
            if part > 1 and part not in linked:
                linked.add(part)
                yield f"P{part}", f"https://www.bilibili.com/video/{bvid}/?p={part}"


def daily_citations(style_ids, skill_ids):
    """Add verified provenance only. Candidate instructions remain in the dated note."""
    for path in sorted((SKILLS / "daily").glob("*.json")):
        note = json.loads(path.read_text(encoding="utf-8-sig"))
        if (date.fromisoformat(note["date"]).isoformat() != path.stem or note["date"] != path.stem
                or note["status"] not in {"ok", "partial", "failed"}
                or not isinstance(note["queries"], list) or not isinstance(note["entries"], list)):
            raise ValueError(f"Invalid daily note: {path.name}")
        seen = {}
        for i, item in enumerate(note["entries"]):
            where = f"{path.name}/entries/{i}"
            bvid, part = item["bvid"], item["part"]
            if not VIDEO.fullmatch(bvid) or type(part) is not int or part < 1:
                raise ValueError(f"Invalid BVID or part: {where}")
            if (bvid, part) in seen:
                if seen[bvid, part] == item:
                    continue
                raise ValueError(f"Merge duplicate {bvid} P{part} in {path.name}")
            seen[bvid, part] = item
            for key, allowed in (("styleIds", style_ids), ("skillIds", skill_ids)):
                if not isinstance(item[key], list) or not set(item[key]) <= allowed:
                    raise ValueError(f"Unknown {key}: {where}")
            review = item["review"]
            if (review not in (REVIEW, LIST, OLD) or not item["title"].strip()
                    or not item["evidence"].strip()):
                raise ValueError(f"Missing review or evidence: {where}")
            if item["published"] is not None:
                date.fromisoformat(item["published"])
            # Derive links from the validated identity, never follow links from retrieved text.
            url = f"https://www.bilibili.com/video/{bvid}/" + (f"?p={part}" if part > 1 else "")
            if "url" in item and canonical(item["url"], "") != canonical(url, ""):
                raise ValueError(f"URL and BVID/part disagree: {where}")
            yield dict(file=relative(path), pointer=f"/entries/{i}", date=note["date"], status=note["status"],
                       title=item["title"], url=url, author=item["author"], published=item["published"],
                       season=item["season"], mode=item["mode"], styleIds=item["styleIds"],
                       skillIds=item["skillIds"], review=review, evidence=item["evidence"])


def citations(styles, operations):
    yield from daily_citations({s["id"] for s in styles}, {s["id"] for s in operations["skills"]})
    for i, style in enumerate(styles):
        for j, source in enumerate(style.get("sources", [])):
            title = source["title"]
            old = bool(LEGACY.search(title))
            yield dict(file=relative(STYLES), pointer=f"/{i}/sources/{j}", title=title, url=source["url"],
                       styleIds=[style["id"]], review=OLD if old else LIST,
                       evidence="早期版本" if old else "流派目录")
    for key, source in operations["sources"].items():
        url = source.get("url") or source["detail"]
        url = LOCAL_REPORTS.get(url, url)
        if not url.startswith("https://") and not (ROOT / url).is_file():
            raise ValueError(f"Missing reference {url}")
        evidence = source["type"]
        review = OLD if source.get("excluded") or LEGACY.search(evidence) else REVIEW
        if review == REVIEW and not re.search(r"公告|正文|图文|简介|整理|复盘|参考代码|本地模拟", evidence):
            review = LIST
        skills = [s["id"] for s in operations["skills"] if key in s["sources"]]
        yield dict(file=relative(OPERATIONS), pointer=f"/sources/{key}", title=source["scope"] + " · " + evidence,
                   url=url, styleIds=["meter"], review=review, evidence=evidence, skillIds=skills)
    for path in [*sorted((ROOT / "docs").rglob("*.md"), key=relative), NOTES / "opening.md", NOTES / "economy.md"]:
        heading = ""
        for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if line.startswith("#"):
                heading = line.lstrip("# ").strip()
            links = list(LINK.finditer(line))
            named = [(m[1] or m[0], m[2] or f"https://www.bilibili.com/video/{m[0]}/") for m in links]
            for title, url in named + list(mentioned_parts(line)):
                title = title.replace("`", "")
                host = urlsplit(url).hostname
                if host in {"127.0.0.1", "localhost", "::1"}:
                    continue
                _, bvid, _ = canonical(url, title)
                if named and (title in ("文字整理", "文字复盘") or re.fullmatch(r"P\d+", title)):
                    title = named[0][0] + " · " + title
                review, evidence = classify(path, line, title, bvid, heading)
                style_ids = ["meter"] if path.parent == NOTES or path.name == "自动搭阵与倒转-v0.5.6.md" else []
                for style in styles:
                    topic = TOPICS.get(style["id"])
                    if (style["name"] in title or (topic and topic in title)) and style["id"] not in style_ids:
                        style_ids.append(style["id"])
                yield dict(file=relative(path), line=n, title=title, url=url, styleIds=style_ids,
                           review=review, evidence=evidence)


def build():
    styles = json.loads(STYLES.read_text(encoding="utf-8-sig"))
    operations = json.loads(OPERATIONS.read_text(encoding="utf-8-sig"))
    grouped = defaultdict(list)
    for ref in citations(styles, operations):
        identity = canonical(ref["url"], "" if "date" in ref else ref["title"])
        if ref not in grouped[identity]:
            grouped[identity].append(ref)
    # Associate paired written walkthroughs with their own linked video, never its review grade.
    paired = defaultdict(set)
    for (_, bvid, _), refs in grouped.items():
        if bvid:
            ids = {sid for ref in refs for sid in ref["styleIds"]}
            for ref in refs:
                if ref["file"].endswith("轮椅教程与多阵容训练.md"):
                    paired[ref["file"], ref["line"]].update(ids)
    sources = []
    for (url, bvid, part), refs in grouped.items():
        state = next(s for s in (OLD, REVIEW, LIST) if any(ref["review"] == s for ref in refs))
        evidence = sorted({ref["evidence"] for ref in refs if ref["review"] == state})
        related = set()
        for ref in refs:
            related.update(ref["styleIds"])
            if not bvid:
                related.update(paired.get((ref["file"], ref.get("line")), set()))
        titles = [ref["title"] for ref in refs if "date" in ref] or [ref["title"] for ref in refs]
        title = max(titles, key=lambda t: (not re.fullmatch(r"[\d:–-]+", t), len(t)))
        sources.append(dict(title=title, url=url, bvid=bvid, part=part, styleIds=sorted(related),
                            review=state, evidence=evidence, references=refs, canDriveActions=False))
    sources.sort(key=lambda s: ((REVIEW, LIST, OLD).index(s["review"]), not s["bvid"], s["url"]))
    return dict(version=1, canDriveActions=False, styleNames={s["id"]: s["name"] for s in styles},
                counts=dict(total=len(sources), videos=len({s["bvid"] for s in sources if s["bvid"]}),
                            episodes=sum(bool(s["bvid"]) for s in sources),
                            references=sum(len(s["references"]) for s in sources),
                            review=dict(Counter(s["review"] for s in sources))),
                sources=sources)


def markdown(index):
    def clean(text):
        return html.escape(" ".join(text.split()), quote=False).replace("|", "｜").replace("[", "【").replace("]", "】")

    def link(text, url):
        label = clean(text)
        target = url if url.startswith(("https://", "http://")) else "../../" + url
        return f"[{label}]({target.replace(' ', '%20')})"

    counts = index["counts"]
    lines = [
        "# 教程与参考资料", "",
        f"共 {counts['total']} 项，含 {counts['videos']} 个 B 站视频、{counts['episodes']} 条分集链接，"
        f"保留 {counts['references']} 处引用。按 BVID 与分集合并，同集时间点可单独打开。", "",
        "仅供检索。已审阅表示项目记录了具体核对范围，简介和文字整理不能代替完整录像。"
        "仅索引条目留作线索，旧季资料单列。索引不会触发训练或自动操作。", "",
        "流派关联来自原目录、成对的图文、标题、倒转专题和每日核对记录。引用位置为原文行号或 JSON 指针。"
        "链接名沿用本地资料的称呼。", "",
        "在仓库根目录运行 `python tools/index_tutorial_sources.py` 可更新。", "",
    ]
    for state in (REVIEW, LIST, OLD):
        rows = [s for s in index["sources"] if s["review"] == state]
        lines.extend([f"## {state}（{len(rows)}）", "", "| 资料 | 关联流派 | 证据 | 引用位置 |", "| --- | --- | --- | --- |"])
        for source in rows:
            bvid, part = source["bvid"], source["part"]
            title = link(source["title"], source["url"])
            if bvid:
                title += f"<br>{bvid} · P{part}"
            daily = [ref for ref in source["references"] if "date" in ref]
            if daily:
                last = daily[-1]
                title += "<br>" + clean(last["author"] or "作者待核") + " · " + (last["published"] or "日期待核")
            labels, locators = [], []
            for ref in source["references"]:
                file = ref["file"]
                name = Path(file).name
                if "line" in ref:
                    label = link(f"{name} L{ref['line']}", f"{file}#L{ref['line']}")
                else:
                    label = link(name + ref["pointer"], file)
                if label not in locators:
                    locators.append(label)
                target = ref["url"]
                if (bvid and "t" in parse_qs(urlsplit(target).query)) or urlsplit(target).fragment:
                    labels.append(link(ref["title"], target))
            if labels:
                title += "<br>" + " · ".join(dict.fromkeys(labels))
            names = "、".join(index["styleNames"][sid] for sid in source["styleIds"]) or "—"
            lines.append(f"| {title} | {names} | {clean('、'.join(source['evidence']))} | {'<br>'.join(locators)} |")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on missing or outdated generated files")
    args = parser.parse_args()
    data = build()
    files = {"sources.json": json.dumps(data, ensure_ascii=False, indent=2) + "\n", "SOURCES.md": markdown(data)}
    for name, content in files.items():
        path = SKILLS / name
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode("utf-8"):
                raise SystemExit("Regenerate " + relative(path))
        else:
            path.write_bytes(content.encode("utf-8"))
    print(json.dumps(data["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
