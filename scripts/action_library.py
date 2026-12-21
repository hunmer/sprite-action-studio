"""Shared action index for the studio CLI and preview server."""
import json
import re
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PRESETS = ROOT / "presets"
DEFAULT_REPOSITORY = "https://github.com/hunmer/sprite-action-library"


def config():
    path = ROOT / "config.local.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def library():
    return (ROOT / Path(config().get("library", "../sprite-action-library")).expanduser()).resolve()


def read_index(source="local"):
    if source == "github":
        cfg = config()
        repo = ((cfg.get("repository") or "").strip() or DEFAULT_REPOSITORY).rstrip("/").removesuffix(".git")
        match = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)", repo)
        if not match:
            raise ValueError("请在 config.local.json 设置 repository 为 https://github.com/用户/仓库")
        prefix = f'https://raw.githubusercontent.com/{match[1]}/{quote(cfg.get("branch") or "main")}/'
        with urlopen(prefix + "catalog.json", timeout=12) as response:
            return json.load(response), prefix
    path = library() / "catalog.json"
    return (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}), "/library/"


def merge(data, pid, index=None):
    extra = (index if index is not None else read_index()[0]).get(pid, {})
    for field in ("actions", "groups", "aliases", "alias_labels"):
        data.setdefault(field, {}).update(extra.get(field, {}))
    if "order" in extra:
        actions = data["actions"]
        ordered = {k: actions[k] for k in extra["order"] if k in actions}
        ordered.update(actions)
        data["actions"] = ordered
    return data


def split(data, base):
    extra = {"order": list(data["actions"])}
    for field in ("actions", "aliases", "alias_labels", "groups"):
        items = data.get(field, {})
        if field == "actions":
            keep = {k:v for k,v in items.items() if k in base}
        elif field == "aliases":
            keep = {k:v for k,v in items.items() if v in base}
        elif field == "alias_labels":
            keep = {k:v for k,v in items.items() if k in data["aliases"]}
        else:
            keep = {k:[a for a in v if a in base or a in data["aliases"]] for k,v in items.items()}
            keep = {k:v for k,v in keep.items() if v}
        extra[field] = {k:v for k,v in items.items() if keep.get(k) != v}
        data[field] = keep
    return extra


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def save(path, data):
    path = Path(path)
    index, _ = read_index()
    index[path.stem] = split(data, json.loads(path.read_text(encoding="utf-8"))["actions"])
    write(library() / "catalog.json", index)
    write(path, data)


def relative(pid, key, strip):
    if not all(re.fullmatch(r"[\w-]+", part) for part in (pid, key)):
        raise ValueError("无效骨架或动作 ID")
    return f"{pid}/{key}/{Path(strip).name}"


def destination(pid, key, strip, strips_dir):
    if key in json.loads((PRESETS / f"{pid}.json").read_text(encoding="utf-8"))["actions"]:
        return Path(strips_dir) / strip
    return library() / relative(pid, key, strip)


def catalog(source, skeleton=None):
    index, prefix = read_index(source)
    result = []
    for path in sorted(PRESETS.glob("*.json")):
        pid = path.stem
        if skeleton and skeleton != pid:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if "actions" not in data or "grid" not in data:
            continue  # auxiliary catalogs (e.g. style_starters.json) are not skeletons
        base = set(data["actions"])
        merge(data, pid, index)
        grid = data["grid"]
        w, h = grid["cell_width"], grid["cell_height"]
        rows = []
        for key, info in data["actions"].items():
            strip = info["strip"]
            bundled = key in base
            rel = f"resources/{pid}/strips/{strip}" if bundled else relative(pid, key, strip)
            count = int(info.get("frame_count") or len(info.get("frames", [])) or 1)
            rows.append(dict(key=key, label=info.get("label", key), category=strip.split("/")[0],
                             strip=rel, frames=max(1,min(count, 512)), fps=float(info.get("fps",8)),
                             back=bool(info.get("back")), loop=bool(info.get("loop")),
                             dataUrl=("/" if bundled else prefix)+quote(rel),
                             aliases=[a for a,k in data["aliases"].items() if k == key]))
            if info.get("mount_strip"):
                for layer in ("mount", "foreground"):
                    file = relative(pid, key, info[layer + "_strip"])
                    rows[-1][layer + "Url"] = prefix + quote(file)
        result.append(dict(id=pid, label=data.get("label", pid), cellW=w, cellH=h,
                           renderStyle=data.get("render_style", "hd" if w>=128 else "pixel"),
                           sideFacing="right" if data.get("species_preset") else "left",
                           footY=data.get("foot_y", h-(10 if h>=128 else 2)), actions=rows))
    if not result:
        raise ValueError("找不到骨架")
    return result


def search(query, source, skeleton):
    for sk in catalog(source, skeleton):
        for row in sk["actions"]:
            if query.casefold() in " ".join([row["key"], row["label"], row["strip"], row["category"], *row["aliases"]]).casefold():
                url = row["dataUrl"]
                location = url if url.startswith("https:") else (library() if url.startswith("/library/") else ROOT) / row["strip"]
                print(sk["id"], row["key"], row["label"], row["frames"], "帧", location, sep="\t")
