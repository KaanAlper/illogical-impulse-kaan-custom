#!/usr/bin/env python3
"""dotsync: GitHub'daki kişisel ayar repo'sunu yerelle karşılaştırır, eksikleri kurar.

Güvenlik modeli
  * Açılışta çalışan `boot` yalnızca VERİ okur (manifest + dosya varlığı + paket sorgusu).
    Manifestten gelen hiçbir komut kullanıcı onayı olmadan çalıştırılmaz.
  * Denetimler (`check`) bildirimsel: exists / file_has / file_lacks. Kabuk komutu yok.
  * Dosya kurulumu yerelde olmayan dosyaları kopyalar. Var olan bir dosyanın üzerine yalnızca
    dotsync'in kendi yazdığı haliyle duruyorsa (parmak izi installed.json'daki kayıtla aynıysa)
    yazar; yerelde değiştirilmiş ya da kaydı olmayan dosyaya kullanıcı seçmedikçe dokunmaz.
  * `status` ve `boot` yalnızca dotsync'in kendi durum dizinine yazar (repo ile aynı olan
    dosyaların parmak izini kaydeder).
  * Açılışta kendi güncellemesini de ilk sırada denetler; kullanıcı onaylamadan kendini güncellemez.

Komutlar: status [--sync] [--include-declined] | apply ID... [--decline ID...] [--update ID...]
          [--overwrite-modified ID...] [--skip-updates ID...] | self-update [--sync] [--check] [--skip]
          | decline ID... | reset | sync | boot | setup
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Iterable

DEFAULT_REPO = "KaanAlper/illogical-impulse-kaan-custom"
KINDS = {"files", "pkgs", "check"}
SELF_SKIP_KEY = "__self__"
SYNC_TIMEOUT_S = 20
CLONE_TIMEOUT_S = 90


class ManifestError(Exception):
    """manifest.json geçersiz ya da güvensiz yol içeriyor."""


# ----------------------------------------------------------------------------- paths


def _xdg(env: str, fallback: str) -> Path:
    return Path(os.environ.get(env) or Path.home() / fallback)


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "dotsync"


def state_dir() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state") / "dotsync"


def repo_dir() -> Path:
    return data_dir() / "repo"


def client_dir() -> Path:
    return data_dir() / "client"


def repo_name() -> str:
    env = os.environ.get("DOTSYNC_REPO")
    if env:
        return env
    cfg = _xdg("XDG_CONFIG_HOME", ".config") / "dotsync" / "config.json"
    try:
        return str(json.loads(cfg.read_text(encoding="utf-8")).get("repo", DEFAULT_REPO))
    except (OSError, ValueError):
        return DEFAULT_REPO


def expand(path: str) -> Path:
    return Path(os.path.expanduser(path))


# ----------------------------------------------------------------------------- manifest


def _safe_rel(rel: str, what: str) -> None:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ManifestError(f"{what}: güvensiz yol {rel!r}")


def load_manifest(repo: Path) -> dict:
    try:
        manifest = json.loads((repo / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"manifest.json okunamadı: {exc}") from exc
    if manifest.get("schema") != 1 or not isinstance(manifest.get("items"), list):
        raise ManifestError("manifest.json: schema 1 ve items listesi bekleniyor")
    seen: set[str] = set()
    for item in manifest["items"]:
        iid = item.get("id")
        if not iid or iid in seen or item.get("kind") not in KINDS:
            raise ManifestError(f"geçersiz ya da yinelenen öğe: {iid!r}")
        seen.add(iid)
        if item["kind"] == "files":
            _safe_rel(item.get("src", ""), f"{iid}.src")
            if not item.get("dest"):
                raise ManifestError(f"{iid}: dest eksik")
            for rel in item.get("executable", []):
                _safe_rel(rel, f"{iid}.executable")
        for ef in item.get("extra_files", []):
            _safe_rel(ef.get("src", ""), f"{iid}.extra_files.src")
        for feat, _parents in _walk_features(item.get("features", [])):
            for ef in feat.get("extra_files", []):
                _safe_rel(ef.get("src", ""), f"{iid}.{feat.get('id', '')}.extra_files.src")
    return manifest


# ----------------------------------------------------------------------------- state


def _path_matches(rel: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        return rel.startswith(pattern[:-2])
    return rel == pattern


def _file_owner(item: dict, rel: str) -> str | None:
    """Dosyayı sahiplenen özelliğin kimliği (özelliklerin `paths` listesi); sahipsizse None (çekirdek)."""
    for feat, _parents in _walk_features(item.get("features", [])):
        if any(_path_matches(rel, pat) for pat in feat.get("paths", [])):
            return feat["id"]
    return None


def _file_pairs(item: dict, repo: Path, chosen: set[str] | None = None) -> list[tuple[str, Path, Path]]:
    """(göreli yol, repo'daki dosya, yereldeki hedef). Sembolik bağlar atlanır.

    `chosen` verilirse (seçilen özellik kimlikleri), seçilmeyen bir özelliğe ait dosyalar atlanır.
    """
    src_root = repo / item["src"]
    dest_root = expand(item["dest"])
    pairs = []
    for dirpath, _dirs, files in os.walk(src_root):
        for name in sorted(files):
            src = Path(dirpath) / name
            if src.is_symlink():
                continue
            rel = src.relative_to(src_root).as_posix()
            if chosen is not None:
                owner = _file_owner(item, rel)
                if owner is not None and owner not in chosen:
                    continue
            pairs.append((rel, src, dest_root / rel))
    return sorted(pairs)


def _extra_file_pairs(
    item: dict, repo: Path, chosen: set[str] | None = None
) -> list[tuple[str, Path, Path, bool]]:
    """Öğe ve seçili özelliklerdeki `extra_files` girdileri: (göreli kaynak, kaynak, hedef, overwrite)."""
    pairs = []
    seen_dest: set[Path] = set()
    entries = list(item.get("extra_files", []))
    for feat, _parents in _walk_features(item.get("features", [])):
        if chosen is None or feat["id"] in chosen:
            entries.extend(feat.get("extra_files", []))
    for ef in entries:
        src = repo / ef["src"]
        if not src.is_file() or src.is_symlink():
            continue
        dest = expand(ef["dest"])
        if dest in seen_dest:
            continue
        seen_dest.add(dest)
        pairs.append((ef["src"], src, dest, bool(ef.get("overwrite", False))))
    return pairs


def _pacman_has(pkg: str) -> bool:
    return subprocess.run(
        ["pacman", "-Q", pkg], capture_output=True, check=False
    ).returncode == 0


def _failed_conditions(conds: Iterable[dict]) -> list[str]:
    failed = []
    for cond in conds:
        if "exists" in cond and not os.path.exists(expand(cond["exists"])):
            failed.append(f"yok: {cond['exists']}")
        elif "file_has" in cond:
            path, needle = cond["file_has"]
            try:
                text = expand(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                failed.append(f"okunamadı: {path}")
                continue
            if needle not in text:
                failed.append(f"{path} içinde '{needle}' yok")
        elif "file_lacks" in cond:
            path, needle = cond["file_lacks"]
            try:
                text = expand(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                failed.append(f"okunamadı: {path}")
                continue
            if needle in text:
                failed.append(f"{path} içinde '{needle}' var")
    return failed


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _all_file_pairs(item: dict, repo: Path, chosen: set[str] | None = None) -> list[tuple[str, Path, Path, bool]]:
    """Öğenin kurduğu her dosya: (göreli ad, kaynak, hedef, çalıştırılabilir mi)."""
    executable = set(item.get("executable", []))
    pairs = [(rel, src, dest, rel in executable) for rel, src, dest in _file_pairs(item, repo, chosen)]
    pairs += [
        (rel, src, dest, rel.endswith(".sh") or rel in executable)
        for rel, src, dest, _ow in _extra_file_pairs(item, repo, chosen)
    ]
    return pairs


def scan_files(
    item: dict, repo: Path, chosen: set[str] | None, installed: dict[str, str], skipped: dict[str, str]
) -> dict:
    """Var olan dosyaları repo ile karşılaştırır.

    updates:   yerel dosya dotsync'in yazdığı gibi duruyor, repo değişmiş -> güvenle güncellenir.
    modified:  yerel dosya repo'dan farklı ve kaydı yok ya da kayıttan farklı -> kullanıcıya sorulur.
    identical: repo ile aynı olanlar (parmak izi kaydedilebilir).
    Atlanmış bir güncelleme (skipped, repo'nun o anki parmak izi) repo yeniden değişene kadar listelenmez.
    Listelerin girdileri: {"rel", "dest", "sha"} (sha = repo'daki dosyanın parmak izi).
    """
    out: dict = {"updates": [], "modified": [], "identical": {}}
    if item["kind"] != "files" or ("when" in item and _failed_conditions(item["when"])):
        return out
    for rel, src, dest, _x in _all_file_pairs(item, repo, chosen):
        if not os.path.lexists(dest) or dest.is_symlink() or not dest.is_file():
            continue
        src_sha, dest_sha = _sha(src), _sha(dest)
        if src_sha == dest_sha:
            out["identical"][str(dest)] = src_sha
            continue
        if skipped.get(str(dest)) == src_sha:
            continue
        kind = "updates" if installed.get(str(dest)) == dest_sha else "modified"
        out[kind].append({"rel": rel, "dest": str(dest), "sha": src_sha})
    return out


def load_map(state: Path, name: str) -> dict[str, str]:
    try:
        data = json.loads((state / name).read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_map(state: Path, name: str, data: dict[str, str]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    tmp = state / (name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(state / name)


def adopt_identical(manifest: dict, repo: Path) -> None:
    """Repo ile aynı duran dosyaların parmak izini kaydeder; böylece sonraki repo değişikliği güvenli güncelleme sayılır."""
    state = state_dir()
    installed = load_map(state, "installed.json")
    chosen_by_item = load_chosen(state)
    before = dict(installed)
    for item in manifest["items"]:
        installed.update(scan_files(item, repo, chosen_by_item.get(item["id"]), {}, {})["identical"])
    if installed != before:
        save_map(state, "installed.json", installed)


# ----------------------------------------------------------------------------- self-update


def _client_files(root: Path) -> dict[str, Path]:
    """İstemci dizinindeki düzenli dosyalar (`__pycache__`, `.pyc` ve geçici dosyalar hariç)."""
    if not root.is_dir():
        return {}
    files: dict[str, Path] = {}
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            if name.endswith((".pyc", ".pyo", ".dotsync-tmp")):
                continue
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue
            files[path.relative_to(root).as_posix()] = path
    return files


def _bundle_sha(files: dict[str, Path]) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(_sha(files[rel]).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def check_self_update(
    repo: Path,
    client: Path | None = None,
    skipped: dict[str, str] | None = None,
    include_skipped: bool = False,
) -> dict:
    """Repo'daki dotsync istemcisiyle kurulu istemciyi karşılaştırır (yalnızca veri okur)."""
    client = client if client is not None else client_dir()
    skipped = skipped if skipped is not None else load_map(state_dir(), "skipped.json")
    src_root = repo / "dotsync"
    empty = {
        "available": False,
        "files": [],
        "changed": [],
        "added": [],
        "removed": [],
        "sha": "",
        "skipped": False,
    }
    if not (src_root / "dotsync.py").is_file() or not (client / "dotsync.py").is_file():
        return empty
    src_files = _client_files(src_root)
    dst_files = _client_files(client)
    changed = [r for r in sorted(src_files) if r in dst_files and _sha(src_files[r]) != _sha(dst_files[r])]
    added = [r for r in sorted(src_files) if r not in dst_files]
    removed = [r for r in sorted(dst_files) if r not in src_files]
    files = sorted(changed + added + removed)
    sha = _bundle_sha(src_files)
    is_skipped = bool(files) and skipped.get(SELF_SKIP_KEY) == sha
    return {
        "available": bool(files) and (include_skipped or not is_skipped),
        "files": files,
        "changed": changed,
        "added": added,
        "removed": removed,
        "sha": sha,
        "skipped": is_skipped,
    }


def _prune_empty_parents(path: Path, stop_at: Path) -> None:
    cur = path.parent
    while cur != stop_at and cur.is_dir():
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def self_update(repo: Path, client: Path | None = None, state: Path | None = None) -> list[str]:
    """Kurulu dotsync istemcisini repo'daki sürümle atomik biçimde günceller."""
    client = client if client is not None else client_dir()
    state = state if state is not None else state_dir()
    src_root = repo / "dotsync"
    src_py = src_root / "dotsync.py"
    if not src_py.is_file() or src_py.is_symlink():
        raise ManifestError("repo'da dotsync/dotsync.py bulunamadı")
    try:
        compile(src_py.read_text(encoding="utf-8"), str(src_py), "exec")
    except (OSError, SyntaxError, ValueError) as exc:
        raise ManifestError(f"repo'daki dotsync.py geçersiz: {exc}") from exc

    src_files = _client_files(src_root)
    for rel in src_files:
        _safe_rel(rel, "dotsync")
    dst_files = _client_files(client)

    updated: list[str] = []
    for rel, src in sorted(src_files.items()):
        dest = client / rel
        needs_exec = rel == "dotsync.py" or rel.endswith(".sh")
        if dest.is_file() and not dest.is_symlink() and _sha(src) == _sha(dest):
            if needs_exec and not os.access(dest, os.X_OK):
                dest.chmod(0o755)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.dotsync-tmp"
        try:
            shutil.copy2(src, tmp)
            if needs_exec:
                tmp.chmod(0o755)
            os.replace(tmp, dest)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        updated.append(rel)

    for rel, dest in sorted(dst_files.items()):
        if rel not in src_files:
            dest.unlink(missing_ok=True)
            _prune_empty_parents(dest, client)
            updated.append(rel)

    for pycache in list(client.rglob("__pycache__")):
        shutil.rmtree(pycache, ignore_errors=True)

    skipped = load_map(state, "skipped.json")
    if SELF_SKIP_KEY in skipped:
        save_map(state, "skipped.json", {k: v for k, v in skipped.items() if k != SELF_SKIP_KEY})
    return updated


def skip_self_update(repo: Path, state: Path | None = None) -> str:
    """Repo'daki mevcut dotsync sürümünü atlanmış olarak işaretler (yeniden değişene kadar sorulmaz)."""
    state = state if state is not None else state_dir()
    src_root = repo / "dotsync"
    if not (src_root / "dotsync.py").is_file():
        return ""
    sha = _bundle_sha(_client_files(src_root))
    skipped = {**load_map(state, "skipped.json"), SELF_SKIP_KEY: sha}
    save_map(state, "skipped.json", skipped)
    return sha


def _missing(
    item: dict, repo: Path, is_pkg_installed: Callable[[str], bool], chosen: set[str] | None = None
) -> list[str]:
    if "when" in item and _failed_conditions(item["when"]):
        return []
    kind = item["kind"]
    if kind == "files":
        missing = [rel for rel, _src, dest in _file_pairs(item, repo, chosen) if not os.path.lexists(dest)]
        missing.extend(rel for rel, _src, dest, _ow in _extra_file_pairs(item, repo, chosen) if not os.path.lexists(dest))
        if "check" in item:
            missing.extend(_failed_conditions(item["check"]))
        return missing
    if kind == "pkgs":
        return [p for p in item["pkgs"] if not is_pkg_installed(p)]
    return _failed_conditions(item.get("check", []))


def _annotate_features(features: list[dict], is_pkg_installed: Callable[[str], bool]) -> list[dict]:
    """Özelliklere `needs` ekler: bir özelliğin kendi paketi/denetimi varsa eksik olanlar (yalnızca bilgi)."""
    out = []
    for feat in features:
        g = dict(feat)
        if "pkgs" in feat or "check" in feat:
            g["needs"] = [p for p in feat.get("pkgs", []) if not is_pkg_installed(p)] + _failed_conditions(feat.get("check", []))
        if "features" in feat:
            g["features"] = _annotate_features(feat["features"], is_pkg_installed)
        out.append(g)
    return out


def _walk_features(features: list[dict], parents: tuple[str, ...] = ()):
    for feat in features:
        yield feat, parents
        yield from _walk_features(feat.get("features", []), parents + (feat["id"],))


def expand_chosen(item: dict, spec: str) -> set[str] | None:
    """`a,b` seçimini ata özelliklerle genişletir. `all` -> None (hepsi)."""
    if spec == "all":
        return None
    chosen = {x.strip() for x in spec.split(",") if x.strip()}
    for feat, parents in _walk_features(item.get("features", [])):
        if feat["id"] in chosen:
            chosen.update(parents)
    return chosen


def compute_status(
    manifest: dict,
    repo: Path,
    declined: set[str],
    is_pkg_installed: Callable[[str], bool] = _pacman_has,
    chosen_by_item: dict[str, set[str]] | None = None,
    installed: dict[str, str] | None = None,
    skipped: dict[str, str] | None = None,
) -> list[dict]:
    if chosen_by_item is None:
        chosen_by_item = load_chosen(state_dir())
    if installed is None:
        installed = load_map(state_dir(), "installed.json")
    if skipped is None:
        skipped = load_map(state_dir(), "skipped.json")
    status = []
    for item in manifest["items"]:
        chosen = chosen_by_item.get(item["id"])
        missing = _missing(item, repo, is_pkg_installed, chosen)
        scan = scan_files(item, repo, chosen, installed, skipped)
        updates = [e["rel"] for e in scan["updates"]]
        modified = [e["rel"] for e in scan["modified"]]
        state = "missing" if missing else ("update" if updates or modified else "ok")
        default_val = bool(item.get("default", True))
        if "default_when" in item:
            default_val = not _failed_conditions(item["default_when"])
        status.append(
            {
                "id": item["id"],
                "title": item.get("title", item["id"]),
                "desc": item.get("desc", ""),
                "kind": item["kind"],
                "state": state,
                "missing": missing,
                "updates": updates,
                "modified": modified,
                "declined": item["id"] in declined,
                "terminal": bool(item.get("terminal")),
                "default": default_val,
                "requires": item.get("requires", []),
                "features": _annotate_features(item.get("features", []), is_pkg_installed),
            }
        )
    return status


def load_chosen(state: Path) -> dict[str, set[str]]:
    """Önceki kurulumda seçilen özellikler (öğe kimliği -> özellik kimlikleri). Kayıt yoksa hepsi seçili sayılır."""
    try:
        data = json.loads((state / "features.json").read_text(encoding="utf-8"))
        return {str(k): {str(x) for x in v} for k, v in data.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_chosen(state: Path, item_id: str, chosen: set[str] | None) -> None:
    data = {k: sorted(v) for k, v in load_chosen(state).items()}
    if chosen is None:
        data.pop(item_id, None)
    else:
        data[item_id] = sorted(chosen)
    state.mkdir(parents=True, exist_ok=True)
    tmp = state / "features.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(state / "features.json")


def pending(status: list[dict]) -> list[dict]:
    return [s for s in status if s["state"] in ("missing", "update") and not s["declined"]]


# ----------------------------------------------------------------------------- declined


def load_declined(state: Path) -> set[str]:
    try:
        data = json.loads((state / "declined.json").read_text(encoding="utf-8"))
        return {str(x) for x in data}
    except (OSError, ValueError, TypeError):
        return set()


def save_declined(state: Path, ids: set[str]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    tmp = state / "declined.json.tmp"
    tmp.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    tmp.replace(state / "declined.json")


# ----------------------------------------------------------------------------- install


def install_files(
    item: dict,
    repo: Path,
    chosen: set[str] | None = None,
    overwrite_modified: bool = False,
    installed: dict[str, str] | None = None,
    skipped: dict[str, str] | None = None,
) -> list[str]:
    """Yerelde olmayan dosyaları kopyalar ve dotsync'in yazdığı gibi duran eski dosyaları günceller.

    Var olan bir dosya, parmak izi `installed` kaydıyla aynıysa güncellenir; kaydı yoksa ya da yerelde
    değiştirilmişse yalnızca `overwrite_modified` ile üzerine yazılır. Repo'nun bu hali için atlanmış
    (`skipped`) bir güncelleme uygulanmaz. `installed` verilirse yazılan ve repo ile zaten aynı olan
    dosyaların parmak izi oraya kaydedilir.
    """
    copied = []
    for rel, src, dest, executable in _all_file_pairs(item, repo, chosen):
        src_sha = _sha(src)
        if os.path.lexists(dest):
            if dest.is_symlink() or not dest.is_file():
                continue
            dest_sha = _sha(dest)
            if dest_sha == src_sha:
                if installed is not None:
                    installed[str(dest)] = src_sha
                continue
            if skipped is not None and skipped.get(str(dest)) == src_sha:
                continue
            untouched = installed is not None and installed.get(str(dest)) == dest_sha
            if not (untouched or overwrite_modified):
                continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        if executable:
            dest.chmod(0o755)
        if installed is not None:
            installed[str(dest)] = src_sha
        copied.append(rel)
    return copied


def build_terminal_script(items: list[dict], repo: Path, feature_map: dict[str, str] | None = None) -> str:
    lines = ["#!/bin/bash", "fail=0"]
    fmap = feature_map or {}
    for item in items:
        cmd = item["install"].replace("{repo}", shlex.quote(str(repo)))
        feats = shlex.quote(fmap.get(item["id"], "all"))
        lines += [
            f"# {item['id']}",
            f"echo; echo '== {item.get('title', item['id'])}'",
            f"export DOTSYNC_FEATURES={feats}",
            f"{cmd} || {{ echo 'HATA: {item['id']}'; fail=1; }}",
        ]
    lines += ["echo", "read -rp 'Kapatmak için Enter...' _", "exit $fail"]
    return "\n".join(lines) + "\n"


def find_terminal(title: str, script: Path) -> list[str] | None:
    forced = os.environ.get("DOTSYNC_TERMINAL")
    candidates = {
        "kitty": ["kitty", "--title", title, "bash", str(script)],
        "foot": ["foot", "-T", title, "bash", str(script)],
        "alacritty": ["alacritty", "-T", title, "-e", "bash", str(script)],
        "xterm": ["xterm", "-T", title, "-e", "bash", str(script)],
    }
    for name in ([forced] if forced else []) + list(candidates):
        if name in candidates and shutil.which(name):
            return candidates[name]
    return None


# ----------------------------------------------------------------------------- sync


def _git(*args: str, cwd: Path | None = None, timeout: int = SYNC_TIMEOUT_S) -> bool:
    helper = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]
    try:
        return subprocess.run(
            ["git", *helper, *args], cwd=cwd, capture_output=True, timeout=timeout, check=False
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sync(repo: Path, name: str) -> bool:
    """Önbelleği günceller. Çevrimdışıysa False döner; var olan önbellek kullanılmaya devam eder."""
    if not (repo / ".git").is_dir():
        repo.parent.mkdir(parents=True, exist_ok=True)
        try:
            url = name if "://" in name else f"https://github.com/{name}.git"
            return subprocess.run(
                ["git", "clone", "--depth", "1", url, str(repo)],
                capture_output=True,
                timeout=CLONE_TIMEOUT_S,
                check=False,
            ).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    return _git("fetch", "--depth", "1", "origin", cwd=repo) and _git(
        "reset", "--hard", "FETCH_HEAD", cwd=repo
    )


# ----------------------------------------------------------------------------- commands


def _emit(**event) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def _load(do_sync: bool) -> tuple[dict, Path]:
    repo = repo_dir()
    if do_sync and not os.environ.get("DOTSYNC_NO_SYNC"):
        sync(repo, repo_name())
    if not (repo / "manifest.json").exists():
        raise ManifestError(f"repo önbelleği yok ({repo}); internet/gh girişini kontrol edin")
    return load_manifest(repo), repo


def cmd_status(args: argparse.Namespace) -> int:
    manifest, repo = _load(args.sync)
    adopt_identical(manifest, repo)
    declined = set() if args.include_declined else load_declined(state_dir())
    status = compute_status(manifest, repo, declined)
    self_upd = check_self_update(repo, include_skipped=args.include_declined)
    print(
        json.dumps(
            {"items": status, "pending": [s["id"] for s in pending(status)], "self_update": self_upd},
            ensure_ascii=False,
        )
    )
    return 0


class SudoSession:
    """Terminal açmadan yönetici komutlarını çalıştırmak için geçici sudo kabuğu.

    Parola yalnızca bellekte ve alt süreçlerin ortam değişkeninde (DOTSYNC_SUDO_PW) tutulur,
    diske yazılmaz. `sudo` adlı sarmalayıcı `-n` bayrağını atıp `sudo -A` ile askpass kullanır;
    böylece kurulum betiklerindeki düz `sudo ...` çağrıları etkileşimsiz çalışır.
    """

    def __init__(self, password: str, real_sudo: str | None = None) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="dotsync-sudo-"))
        self.dir.chmod(0o700)
        real = real_sudo or shutil.which("sudo") or "/usr/bin/sudo"
        askpass = self.dir / "askpass"
        askpass.write_text("#!/bin/sh\nprintf '%s\\n' \"$DOTSYNC_SUDO_PW\"\n")
        shim = self.dir / "sudo"
        shim.write_text(
            "#!/bin/bash\n"
            "args=()\n"
            'for a in "$@"; do [ "$a" = "-n" ] || args+=("$a"); done\n'
            f'exec {shlex.quote(real)} -A "${{args[@]}}"\n'
        )
        askpass.chmod(0o700)
        shim.chmod(0o700)
        self.password = password

    def env(self, base: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(base if base is not None else os.environ)
        env["PATH"] = f"{self.dir}:{env.get('PATH', '')}"
        env["SUDO_ASKPASS"] = str(self.dir / "askpass")
        env["DOTSYNC_SUDO_PW"] = self.password
        return env

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        self.password = ""


def _run_install(item: dict, repo: Path, env: dict[str, str] | None = None) -> bool:
    """Terminal gerektirmeyen öğelerin `install` komutu (varsa)."""
    cmd = item.get("install")
    if not cmd:
        return True
    cmd = cmd.replace("{repo}", shlex.quote(str(repo)))
    # Parolalı (arka plan) kurulumda betik stdin'den okumaya çalışıp takılmasın
    stdin = subprocess.DEVNULL if env and "DOTSYNC_SUDO_PW" in env else None
    return subprocess.run(["bash", "-c", cmd], env=env, stdin=stdin, check=False).returncode == 0


def _run_post(item: dict, env: dict[str, str] | None = None) -> bool:
    ok = True
    for cmd in item.get("post", []):
        ok = subprocess.run(["bash", "-c", cmd], env=env, check=False).returncode == 0 and ok
    return ok


def _install_features(
    item: dict, chosen: set[str] | None, repo: Path, env: dict[str, str], have_sudo: bool
) -> tuple[bool, str]:
    """Seçilen özelliklerin kendi paketlerini/kurulumunu yapar (ör. canlı duvar kâğıdı -> ffmpeg).

    Yönetici parolası (sudo oturumu) ya da etkileşimli terminal yoksa kurulum denenmez; not olarak bildirilir.
    """
    ok, skipped = True, []
    interactive = sys.stdin.isatty()
    for feat, _parents in _walk_features(item.get("features", [])):
        cmd = feat.get("install")
        if not cmd or (chosen is not None and feat["id"] not in chosen):
            continue
        needs = _annotate_features([feat], _pacman_has)[0].get("needs", [])
        if not needs:
            continue
        if not have_sudo and not interactive:
            skipped.append(feat.get("title", feat["id"]))
            continue
        cmd = cmd.replace("{repo}", shlex.quote(str(repo)))
        stdin = subprocess.DEVNULL if have_sudo else None
        if subprocess.run(["bash", "-c", cmd], env=env, stdin=stdin, check=False).returncode != 0:
            ok = False
    note = ("kurulmadı (parola gerekir): " + ", ".join(skipped)) if skipped else ""
    return ok, note


def cmd_apply(args: argparse.Namespace) -> int:
    manifest, repo = _load(False)
    by_id = {i["id"]: i for i in manifest["items"]}
    unknown = [
        i for i in args.ids + args.decline + args.update + args.overwrite_modified + args.skip_updates
        if i not in by_id
    ]
    if unknown:
        _emit(event="error", detail=f"bilinmeyen öğe: {', '.join(unknown)}")
        return 2

    sudo: SudoSession | None = None
    if getattr(args, "password_stdin", False):
        pw = sys.stdin.readline().rstrip("\n")
        if pw:
            sudo = SudoSession(pw, os.environ.get("DOTSYNC_REAL_SUDO"))

    state = state_dir()
    save_declined(state, (load_declined(state) | set(args.decline)) - set(args.ids))
    installed = load_map(state, "installed.json")
    skipped = load_map(state, "skipped.json")
    chosen_by_item = load_chosen(state)

    # Atlanan güncellemeler: repo'daki bu hal için bir daha sorulmaz (repo yeniden değişirse sorulur)
    for iid in args.skip_updates:
        scan = scan_files(by_id[iid], repo, chosen_by_item.get(iid), installed, {})
        for e in scan["updates"] + scan["modified"]:
            skipped[e["dest"]] = e["sha"]

    feature_map: dict[str, str] = {}
    for spec in getattr(args, "features", []) or []:
        if ":" in spec:
            fid, flist = spec.split(":", 1)
            feature_map[fid] = flist

    wanted = [i for i in manifest["items"] if i["id"] in set(args.ids)]
    healthy = {s["id"] for s in compute_status(manifest, repo, set()) if s["state"] == "ok"}
    done: dict[str, bool] = {}
    terminal_batch: list[dict] = []

    for item in wanted:
        iid = item["id"]
        blockers = [r for r in item.get("requires", []) if r not in healthy and r not in args.ids]
        if blockers:
            _emit(event="done", id=iid, ok=False, detail=f"önkoşul eksik: {', '.join(blockers)}")
            done[iid] = False
            continue
        if item.get("terminal") and not sudo:
            terminal_batch.append(item)
            continue
        _emit(event="start", id=iid)
        try:
            item_env = {**os.environ, "DOTSYNC_FEATURES": feature_map.get(iid, "all")}
            chosen = expand_chosen(item, feature_map.get(iid, "all"))
            if chosen is not None:
                item_env["DOTSYNC_FEATURES"] = ",".join(sorted(chosen))
            if sudo:
                item_env = sudo.env(item_env)
            if getattr(args, "skip_feature_install", False):
                feat_ok, feat_note = True, ""
            else:
                feat_ok, feat_note = _install_features(item, chosen, repo, item_env, bool(sudo))
            if item["kind"] == "files":
                save_chosen(state, iid, chosen)
            copied = (
                install_files(item, repo, chosen, iid in args.overwrite_modified, installed, skipped)
                if item["kind"] == "files" else []
            )
            ran = _run_install(item, repo, item_env) and _run_post(item, item_env)
            # Çıkış koduna değil gerçek duruma güven: öğe artık eksiksiz mi?
            # (üzerine yazılmayan, yerelde değiştirilmiş dosyalar öğeyi eksik yapmaz)
            now = {s["id"]: s for s in compute_status(manifest, repo, set())}[iid]
            ok = ran and feat_ok and now["state"] != "missing"
            detail = f"{len(copied)} dosya kopyalandı" if item["kind"] == "files" and copied else ("uygulandı" if item["kind"] == "files" else "")
            if not ok and now["missing"]:
                detail = "eksik kaldı: " + ", ".join(now["missing"][:3])
            elif feat_note:
                detail = feat_note
        except OSError as exc:
            ok, detail = False, str(exc)
        done[iid] = ok
        _emit(event="done", id=iid, ok=ok, detail=detail)

    # Kurulu öğelerin güncellemesi: kayıtlı özellik seçimiyle, paket kurulumu olmadan; dosya değiştiyse `post` çalışır
    for item in [i for i in manifest["items"] if i["id"] in set(args.update) - set(args.ids)]:
        iid = item["id"]
        _emit(event="start", id=iid)
        try:
            chosen = chosen_by_item.get(iid)
            overwrite = iid in args.overwrite_modified
            # Üzerine yaz seçildiyse daha önce atlanmış olanlar da yazılır
            copied = install_files(item, repo, chosen, overwrite, installed, None if overwrite else skipped)
            # Üzerine yazılmayan yerel değişiklikler: repo'nun bu hali için bir daha sorulmaz
            for e in scan_files(item, repo, chosen, installed, {})["modified"]:
                skipped[e["dest"]] = e["sha"]
            env = {**os.environ, "DOTSYNC_FEATURES": ",".join(sorted(chosen)) if chosen is not None else "all"}
            ok = _run_post(item, env) if copied else True
            detail = f"{len(copied)} dosya güncellendi" if copied else "değişiklik yok"
        except OSError as exc:
            ok, detail = False, str(exc)
        done[iid] = ok
        _emit(event="done", id=iid, ok=ok, detail=detail)

    save_map(state, "installed.json", installed)
    save_map(state, "skipped.json", skipped)

    if terminal_batch:
        for item in terminal_batch:
            _emit(event="start", id=item["id"])
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as fh:
            fh.write(build_terminal_script(terminal_batch, repo, feature_map))
            script = Path(fh.name)
        cmd = find_terminal("dotsync", script)
        if cmd is None:
            for item in terminal_batch:
                _emit(event="done", id=item["id"], ok=False, detail="terminal bulunamadı (kitty/foot/alacritty/xterm)")
        else:
            subprocess.run(cmd, check=False)
            after = {s["id"]: s for s in compute_status(manifest, repo, set())}
            for item in terminal_batch:
                ok = after[item["id"]]["state"] == "ok"
                done[item["id"]] = ok
                _emit(event="done", id=item["id"], ok=ok, detail="" if ok else "terminalde tamamlanmadı")
        script.unlink(missing_ok=True)

    if sudo:
        sudo.close()
    _emit(event="finished", ok=all(done.values()) if done else True)
    return 0 if all(done.values()) else 1


def cmd_decline(args: argparse.Namespace) -> int:
    state = state_dir()
    save_declined(state, load_declined(state) | set(args.ids))
    return 0


def cmd_reset(_args: argparse.Namespace) -> int:
    state = state_dir()
    save_declined(state, set())
    skipped = load_map(state, "skipped.json")
    if SELF_SKIP_KEY in skipped:
        save_map(state, "skipped.json", {k: v for k, v in skipped.items() if k != SELF_SKIP_KEY})
    return 0


def cmd_sync(_args: argparse.Namespace) -> int:
    return 0 if sync(repo_dir(), repo_name()) else 1


def cmd_self_update(args: argparse.Namespace) -> int:
    repo = repo_dir()
    if args.sync and not os.environ.get("DOTSYNC_NO_SYNC"):
        sync(repo, repo_name())
    if args.check:
        info = check_self_update(repo, include_skipped=args.include_skipped)
        print(json.dumps(info, ensure_ascii=False))
        return 0
    if args.skip:
        sha = skip_self_update(repo)
        _emit(event="skipped", ok=bool(sha), sha=sha)
        return 0
    _emit(event="start", id="dotsync")
    try:
        updated = self_update(repo)
    except (ManifestError, OSError) as exc:
        _emit(event="done", id="dotsync", ok=False, detail=str(exc))
        _emit(event="finished", ok=False)
        return 1
    detail = f"{len(updated)} dosya güncellendi" if updated else "zaten güncel"
    _emit(event="done", id="dotsync", ok=True, detail=detail)
    _emit(event="finished", ok=True)
    return 0


def _launch_ui(mode: str | None, extra_env: dict[str, str] | None = None) -> int:
    ui = Path(__file__).resolve().parent / "ui"
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("DOTSYNC_MODE", "DOTSYNC_ORIGIN_MODE")
    }
    env["DOTSYNC_BIN"] = str(Path(__file__).resolve())
    if mode:
        env["DOTSYNC_MODE"] = mode
    if extra_env:
        env.update(extra_env)
    return subprocess.run(["qs", "-p", str(ui)], env=env, check=False).returncode


def _reexec_self(cmd: str, extra_args: list[str]) -> int:
    """Güncellenen istemciyi yerine geçerek (execv) yeniden başlatır."""
    new_bin = client_dir() / "dotsync.py"
    os.execv(sys.executable, [sys.executable, str(new_bin), cmd, *extra_args])
    return 0


def _maybe_self_update(repo: Path, origin: str, include_skipped: bool) -> int | None:
    """Önce dotsync istemcisinin kendi güncellemesini denetler.

    Güncelleme penceresi açıldıysa dönüş kodunu (veya re-exec sonucunu) verir;
    güncelleme yoksa None döner ve normal eklenti denetimi sürer.
    """
    info = check_self_update(repo, include_skipped=include_skipped)
    if not info["available"]:
        return None
    if os.environ.get("DOTSYNC_NO_UI"):
        return 0
    _launch_ui("self-update", {"DOTSYNC_ORIGIN_MODE": origin})
    if not check_self_update(repo, skipped={})["available"]:
        return _reexec_self(origin, ["--no-sync", "--after-self-update"])
    return 0


def cmd_boot(args: argparse.Namespace) -> int:
    """Açılış denetimi: önce dotsync'in kendisini, sonra eklentileri denetler; eksik yoksa sessizdir."""
    repo = repo_dir()
    if not getattr(args, "no_sync", False) and not os.environ.get("DOTSYNC_NO_SYNC"):
        sync(repo, repo_name())
    after_self = getattr(args, "after_self_update", False)
    if not after_self:
        rc = _maybe_self_update(repo, "boot", include_skipped=False)
        if rc is not None:
            return rc
    try:
        manifest, repo = _load(False)
    except ManifestError as exc:
        print(f"dotsync: {exc}", file=sys.stderr)
        return 0
    adopt_identical(manifest, repo)
    status = compute_status(manifest, repo, load_declined(state_dir()))
    if not pending(status):
        if after_self and not os.environ.get("DOTSYNC_NO_UI"):
            return _launch_ui("self-updated", None)
        return 0
    if os.environ.get("DOTSYNC_NO_UI"):
        return 0
    return _launch_ui(None, None)


def cmd_setup(args: argparse.Namespace) -> int:
    """Kurulum ekranı: önce dotsync güncellemesini, sonra tüm öğeleri gösterir."""
    repo = repo_dir()
    if not getattr(args, "no_sync", False) and not os.environ.get("DOTSYNC_NO_SYNC"):
        sync(repo, repo_name())
    if not getattr(args, "after_self_update", False):
        rc = _maybe_self_update(repo, "setup", include_skipped=True)
        if rc is not None:
            return rc
    _load(False)  # ManifestError main'de yakalanır
    if os.environ.get("DOTSYNC_NO_UI"):
        return 0
    return _launch_ui("setup", None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dotsync", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("status")
    p.add_argument("--sync", action="store_true")
    p.add_argument("--include-declined", action="store_true", help="reddedilenleri de bekleyen say")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("apply")
    p.add_argument("ids", nargs="*", default=[])
    p.add_argument("--decline", nargs="*", default=[])
    p.add_argument("--features", nargs="*", default=[], help="id:feat1,feat2 biçiminde alt özellik seçimi")
    p.add_argument("--skip-feature-install", action="store_true", help="özelliklerin paket kurulumlarını atla (Daha sonra)")
    p.add_argument("--password-stdin", action="store_true", help="yönetici parolasını stdin'den oku; terminal açmadan kur")
    p.add_argument("--update", nargs="*", default=[], help="kurulu öğenin eskiyen dosyalarını güncelle")
    p.add_argument("--overwrite-modified", nargs="*", default=[], help="bu öğelerde yerelde değiştirilmiş dosyaların da üzerine yaz")
    p.add_argument("--skip-updates", nargs="*", default=[], help="bu öğelerin şu anki güncellemelerini atla (repo yeniden değişince sorulur)")
    p.set_defaults(fn=cmd_apply)

    p = sub.add_parser("decline")
    p.add_argument("ids", nargs="+")
    p.set_defaults(fn=cmd_decline)

    p = sub.add_parser("self-update")
    p.add_argument("--sync", action="store_true", help="önce GitHub deposunu tazele")
    p.add_argument("--check", action="store_true", help="güncelleme durumunu JSON olarak yaz")
    p.add_argument("--include-skipped", action="store_true", help="atlanan sürümü de güncel değil say")
    p.add_argument("--skip", action="store_true", help="repo'daki bu sürümü atla (değişene kadar sorulmaz)")
    p.set_defaults(fn=cmd_self_update)

    sub.add_parser("reset").set_defaults(fn=cmd_reset)
    sub.add_parser("sync").set_defaults(fn=cmd_sync)

    p = sub.add_parser("boot")
    p.add_argument("--no-sync", action="store_true", help="GitHub senkronunu atla")
    p.add_argument("--after-self-update", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_boot)

    p = sub.add_parser("setup")
    p.add_argument("--no-sync", action="store_true", help="GitHub senkronunu atla")
    p.add_argument("--after-self-update", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_setup)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except ManifestError as exc:
        print(f"dotsync: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
