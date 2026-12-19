"""Install the GitHub action library into the local library path.

Triggered by the preview page's install button. Runs in a daemon thread
and keeps a shared progress state that the server reports through
/api/install/status, so the page can poll download progress.
Standard library only, like the rest of the studio tooling.
"""
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from action_library import DEFAULT_REPOSITORY, config, library

CHUNK = 65536
TIMEOUT_DOWNLOAD = 60
TIMEOUT_GIT = 900

_state = {
    "busy": False,
    "phase": "idle",  # idle | prepare | download | extract | swap | done | error
    "method": "",     # git | tar | git-pull
    "downloaded": 0,
    "total": 0,
    "message": "",
    "error": "",
}
_lock = threading.Lock()
_git_tool = None


def repo_info():
    """Return (owner/repo, branch) from config.local.json or the default."""
    cfg = config()
    repo = ((cfg.get("repository") or "").strip() or DEFAULT_REPOSITORY).rstrip("/").removesuffix(".git")
    match = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)", repo)
    if not match:
        raise ValueError("请在 config.local.json 设置 repository 为 https://github.com/用户/仓库")
    branch = str(cfg.get("branch") or "main").strip() or "main"
    return match[1], branch


def git_available():
    global _git_tool
    if _git_tool is None:
        try:
            subprocess.run(["git", "--version"], capture_output=True,
                           timeout=15, check=True)
            _git_tool = True
        except (OSError, subprocess.SubprocessError):
            _git_tool = False
    return _git_tool


def _set(**kw):
    with _lock:
        _state.update(kw)


def snapshot():
    """Point-in-time status for the page; never raises for config problems."""
    lib = library()
    try:
        slug, branch = repo_info()
        repo = {"repository": f"https://github.com/{slug}", "branch": branch}
    except (OSError, ValueError) as exc:
        repo = {"repository": "", "branch": "", "error": str(exc)}
    with _lock:
        live = dict(_state)
    return {
        "installed": (lib / "catalog.json").is_file(),
        "git": (lib / ".git").exists(),
        "gitTool": git_available(),
        "path": str(lib),
        **repo,
        **live,
    }


def start():
    """Kick off an install/update thread. Returns False when one is running."""
    with _lock:
        if _state["busy"]:
            return False
        _state.update(busy=True, phase="prepare", method="", downloaded=0,
                      total=0, message="准备下载", error="")
    threading.Thread(target=_run, daemon=True).start()
    return True


def _run():
    tmp = None
    try:
        lib = library()
        slug, branch = repo_info()
        if (lib / ".git").is_dir() and git_available():
            _set(method="git-pull", phase="download", message="git pull 更新中")
            _git_pull(lib)
            _set(phase="done", message=f"已更新 {lib}")
            return
        if lib.is_dir() and any(lib.iterdir()) and not (lib / "catalog.json").is_file():
            raise ValueError(f"目标目录已存在且不是动作库：{lib}，请先移走或修改 config.local.json 的 library")
        tmp = Path(tempfile.mkdtemp(prefix="sal-install-", dir=_parent(lib)))
        staging = (_clone(slug, branch, tmp) if git_available()
                   else _download_tarball(slug, branch, tmp))
        if not (staging / "catalog.json").is_file():
            raise ValueError("下载内容缺少 catalog.json，不是动作库")
        _set(phase="swap", message="替换本地库")
        _swap(staging, lib)
        _set(phase="done", message=f"已安装到 {lib}")
    except Exception as exc:  # noqa: BLE001 - surface any failure to the page
        _set(phase="error", error=str(exc) or repr(exc))
    finally:
        if tmp is not None:
            _cleanup(tmp)
        _set(busy=False)


def _parent(lib):
    lib.parent.mkdir(parents=True, exist_ok=True)
    return str(lib.parent)


def _git_pull(lib):
    proc = subprocess.run(["git", "-C", str(lib), "pull", "--ff-only"],
                          capture_output=True, text=True, timeout=TIMEOUT_GIT)
    if proc.returncode != 0:
        raise RuntimeError("git pull 失败：" + (proc.stderr or "").strip()[-400:])


def _clone(slug, branch, tmp):
    _set(method="git", phase="download", message="git clone 中")
    target = tmp / "repo"
    proc = subprocess.run(
        ["git", "clone", "--depth", "1", "--branch", branch,
         f"https://github.com/{slug}.git", str(target)],
        capture_output=True, text=True, timeout=TIMEOUT_GIT)
    if proc.returncode != 0:
        raise RuntimeError("git clone 失败：" + (proc.stderr or "").strip()[-400:])
    return target


def _download_tarball(slug, branch, tmp):
    _set(method="tar", phase="download", message="下载压缩包中")
    url = f"https://codeload.github.com/{slug}/tar.gz/{quote(branch)}"
    archive = tmp / "library.tar.gz"
    got = 0
    with urlopen(url, timeout=TIMEOUT_DOWNLOAD) as resp, archive.open("wb") as fh:
        _set(total=int(resp.headers.get("Content-Length") or 0))
        while True:
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            fh.write(chunk)
            got += len(chunk)
            _set(downloaded=got, message="下载压缩包中")
    _set(phase="extract", message="解压中")
    unpack = tmp / "unpack"
    unpack.mkdir()
    _safe_extract(archive, unpack)
    tops = [p for p in unpack.iterdir() if p.is_dir()]
    if len(tops) != 1:
        raise ValueError("压缩包结构与动作库不符")
    return tops[0]


def _safe_extract(archive, dest):
    with tarfile.open(archive, "r:gz") as tar:
        try:
            tar.extractall(dest, filter="data")
        except TypeError:  # Python without the filter backport
            root = dest.resolve()
            for member in tar.getmembers():
                if not str((dest / member.name).resolve()).startswith(str(root)):
                    raise ValueError("压缩包内含非法路径")
            tar.extractall(dest)


def _swap(staging, lib):
    if lib.exists():
        backup = lib.with_name(lib.name + ".bak")
        if backup.is_dir():
            _rmtree(backup)
        elif backup.exists():
            backup.unlink()
        lib.rename(backup)
    shutil.move(str(staging), str(lib))


def _rmtree(path):
    """rmtree that clears the read-only bit git puts on pack/object files."""
    def _force(func, target, exc_info):
        os.chmod(target, stat.S_IWRITE)
        func(target)
    shutil.rmtree(path, onerror=_force)


def _cleanup(path):
    try:
        _rmtree(path)
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
