"""dotsync çekirdeği: durum hesabı, güvenli kopyalama, reddedilenleri hatırlama."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dotsync"))
import dotsync  # noqa: E402


REPO_TEXT = {"one.txt": "1", "run.sh": "#!/bin/sh\n", "sub/two.txt": "2"}


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "items/a/sub").mkdir(parents=True, exist_ok=True)
    (repo / "items/a/one.txt").write_text("1")
    (repo / "items/a/run.sh").write_text("#!/bin/sh\n")
    (repo / "items/a/sub/two.txt").write_text("2")
    manifest = {
        "schema": 1,
        "items": [
            {
                "id": "a",
                "title": "A",
                "desc": "d",
                "kind": "files",
                "src": "items/a",
                "dest": str(tmp_path / "home/a"),
                "executable": ["run.sh"],
            },
            {
                "id": "p",
                "title": "P",
                "desc": "d",
                "kind": "pkgs",
                "pkgs": ["foo", "bar"],
                "install": "true",
            },
            {
                "id": "c",
                "title": "C",
                "desc": "d",
                "kind": "check",
                "check": [
                    {"exists": str(tmp_path / "marker")},
                    {"file_lacks": [str(tmp_path / "cfg.ini"), "device = none"]},
                ],
                "requires": ["p"],
                "install": "true",
            },
        ],
    }
    (repo / "manifest.json").write_text(json.dumps(manifest))
    return repo


def states(tmp_path, installed=(), declined=()):
    repo = make_repo(tmp_path)
    manifest = dotsync.load_manifest(repo)
    return {
        s["id"]: s
        for s in dotsync.compute_status(
            manifest, repo, set(declined), is_pkg_installed=lambda p: p in installed
        )
    }


def test_files_item_missing_lists_every_absent_file(tmp_path):
    s = states(tmp_path)["a"]
    assert s["state"] == "missing"
    assert sorted(s["missing"]) == ["one.txt", "run.sh", "sub/two.txt"]


def test_files_item_ok_when_all_present(tmp_path):
    dest = tmp_path / "home/a"
    (dest / "sub").mkdir(parents=True)
    for rel in ("one.txt", "run.sh", "sub/two.txt"):
        (dest / rel).write_text(REPO_TEXT[rel])  # repo ile aynı içerik
    assert states(tmp_path)["a"]["state"] == "ok"


def test_pkgs_item_reports_only_absent_packages(tmp_path):
    s = states(tmp_path, installed={"foo"})["p"]
    assert s["state"] == "missing"
    assert s["missing"] == ["bar"]


def test_pkgs_item_ok_when_all_installed(tmp_path):
    assert states(tmp_path, installed={"foo", "bar"})["p"]["state"] == "ok"


def test_check_item_declarative_conditions(tmp_path):
    assert states(tmp_path)["c"]["state"] == "missing"  # marker yok
    (tmp_path / "marker").write_text("")
    (tmp_path / "cfg.ini").write_text("device = none\n")
    assert states(tmp_path)["c"]["state"] == "missing"  # satır hâlâ var
    (tmp_path / "cfg.ini").write_text("device = /dev/video2\n")
    assert states(tmp_path)["c"]["state"] == "ok"


def test_declined_items_are_flagged_not_hidden(tmp_path):
    s = states(tmp_path, declined={"a"})["a"]
    assert s["state"] == "missing"
    assert s["declined"] is True


def test_pending_excludes_ok_and_declined(tmp_path):
    repo = make_repo(tmp_path)
    manifest = dotsync.load_manifest(repo)
    status = dotsync.compute_status(
        manifest, repo, {"p"}, is_pkg_installed=lambda p: False
    )
    assert [s["id"] for s in dotsync.pending(status)] == ["a", "c"]


def test_install_files_copies_only_missing_and_never_overwrites(tmp_path):
    repo = make_repo(tmp_path)
    item = dotsync.load_manifest(repo)["items"][0]
    dest = Path(item["dest"])
    dest.mkdir(parents=True)
    (dest / "one.txt").write_text("LOKAL")  # kullanıcının kendi dosyası

    copied = dotsync.install_files(item, repo)

    assert sorted(copied) == ["run.sh", "sub/two.txt"]
    assert (dest / "one.txt").read_text() == "LOKAL"
    assert (dest / "sub/two.txt").read_text() == "2"
    assert os.access(dest / "run.sh", os.X_OK)
    assert not os.access(dest / "sub/two.txt", os.X_OK)


def test_files_item_rejects_path_escape(tmp_path):
    repo = make_repo(tmp_path)
    manifest = json.loads((repo / "manifest.json").read_text())
    manifest["items"][0]["src"] = "../outside"
    (repo / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(dotsync.ManifestError):
        dotsync.load_manifest(repo)


def test_declined_roundtrip_and_reset(tmp_path):
    state = tmp_path / "state"
    assert dotsync.load_declined(state) == set()
    dotsync.save_declined(state, {"a", "b"})
    assert dotsync.load_declined(state) == {"a", "b"}
    dotsync.save_declined(state, set())
    assert dotsync.load_declined(state) == set()


def test_declined_file_corrupt_is_treated_as_empty(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "declined.json").write_text("{bozuk")
    assert dotsync.load_declined(state) == set()


def test_terminal_script_orders_items_and_exits_nonzero_on_failure(tmp_path):
    repo = make_repo(tmp_path)
    manifest = dotsync.load_manifest(repo)
    items = [manifest["items"][1], manifest["items"][2]]
    script = dotsync.build_terminal_script(items, repo)
    assert script.index("# p") < script.index("# c")
    assert "{repo}" not in script
    assert str(repo) in script or "true" in script


# ------------------------------------------------------------------ CLI (apply / boot)


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    """repo önbelleğini ve durum dizinini tmp'e yönlendirir; gerçek HOME'a dokunmaz."""
    data = tmp_path / "xdg-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("DOTSYNC_NO_UI", "1")
    monkeypatch.setattr(dotsync, "sync", lambda *a, **k: True)  # testler ağa/gh'a gitmesin
    repo = make_repo(tmp_path)
    (data / "dotsync").mkdir(parents=True)
    (data / "dotsync" / "repo").symlink_to(repo)
    return tmp_path


def events(capsys):
    return [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]


def test_apply_installs_files_and_reports_done(cli_env, capsys):
    rc = dotsync.main(["apply", "a"])
    out = events(capsys)
    assert rc == 0
    assert {"event": "done", "id": "a", "ok": True, "detail": "3 dosya kopyalandı"} in out
    assert (cli_env / "home/a/sub/two.txt").exists()


def test_apply_marks_item_failed_when_install_leaves_it_missing(cli_env, capsys):
    """install komutu 'true' ama marker oluşmuyor: başarılı DİYE rapor edilmemeli."""
    rc = dotsync.main(["apply", "c"])  # c, p'ye bağlı ama p seçilmedi -> önkoşul engeli
    out = events(capsys)
    assert rc == 1
    done = [e for e in out if e["event"] == "done"][0]
    assert done["ok"] is False


def test_apply_runs_install_command_and_verifies_result(cli_env, capsys):
    marker = cli_env / "marker"
    repo = dotsync.repo_dir()
    manifest = json.loads((repo / "manifest.json").read_text())
    for it in manifest["items"]:
        if it["id"] == "c":
            it["requires"] = []
            it["install"] = f"touch {marker}; echo 'device = /dev/video2' > {cli_env / 'cfg.ini'}"
    (repo / "manifest.json").write_text(json.dumps(manifest))
    rc = dotsync.main(["apply", "c"])
    out = events(capsys)
    assert rc == 0
    assert marker.exists()
    assert [e for e in out if e["event"] == "done"][0]["ok"] is True


def test_apply_decline_remembers_unchecked_and_forgets_installed(cli_env, capsys):
    state = dotsync.state_dir()
    dotsync.save_declined(state, {"a"})  # daha önce reddedilmişti
    dotsync.main(["apply", "a", "--decline", "p"])
    assert dotsync.load_declined(state) == {"p"}  # a kuruldu -> unutuldu; p reddedildi


def test_apply_rejects_unknown_ids(cli_env, capsys):
    assert dotsync.main(["apply", "yok"]) == 2
    assert events(capsys)[0]["event"] == "error"


def test_decline_and_reset_commands(cli_env):
    dotsync.main(["decline", "a", "p"])
    assert dotsync.load_declined(dotsync.state_dir()) == {"a", "p"}
    dotsync.main(["reset"])
    assert dotsync.load_declined(dotsync.state_dir()) == set()


def test_status_command_lists_pending_without_declined(cli_env, capsys):
    dotsync.main(["decline", "a"])
    dotsync.main(["status"])
    data = json.loads(capsys.readouterr().out)
    assert "a" not in data["pending"]
    assert {i["id"] for i in data["items"]} == {"a", "p", "c"}


def test_boot_is_silent_and_does_not_launch_ui_when_nothing_pending(cli_env, monkeypatch):
    calls = []
    monkeypatch.setattr(dotsync.subprocess, "run", lambda *a, **k: calls.append(a) or None)
    dotsync.main(["decline", "a", "p", "c"])
    monkeypatch.undo()
    monkeypatch.setenv("XDG_DATA_HOME", str(cli_env / "xdg-data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(cli_env / "xdg-state"))
    monkeypatch.setenv("DOTSYNC_NO_UI", "1")
    assert dotsync.main(["boot"]) == 0


def test_status_include_declined_clears_declined_flag(cli_env, capsys):
    dotsync.main(["decline", "a"])
    dotsync.main(["status", "--include-declined"])
    data = json.loads(capsys.readouterr().out)
    assert "a" in data["pending"]
    assert all(not i["declined"] for i in data["items"])


def test_setup_always_launches_ui_in_setup_mode(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    dotsync.main(["decline", "a", "p", "c"])  # hiçbiri bekleyen değil
    launched = {}

    def fake_run(cmd, env=None, **_kw):
        launched["cmd"], launched["env"] = cmd, env
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(dotsync.subprocess, "run", fake_run)
    assert dotsync.main(["setup"]) == 0
    assert launched["cmd"][0] == "qs" and launched["cmd"][1] == "-p"
    assert launched["env"]["DOTSYNC_MODE"] == "setup"


def test_setup_respects_no_ui(cli_env, monkeypatch):
    monkeypatch.setattr(dotsync.subprocess, "run", lambda *a, **k: pytest.fail("UI açılmamalıydı"))
    assert dotsync.main(["setup"]) == 0


def test_boot_does_not_set_setup_mode(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    launched = {}

    def fake_run(cmd, env=None, **_kw):
        launched["env"] = env
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(dotsync.subprocess, "run", fake_run)
    dotsync.main(["boot"])
    assert "DOTSYNC_MODE" not in launched["env"]


def test_check_file_has_condition(tmp_path):
    cfg = tmp_path / "pam"
    conds = [{"file_has": [str(cfg), "pam_howdy.so"]}]
    assert dotsync._failed_conditions(conds)  # dosya yok -> başarısız
    cfg.write_text("auth include system-login\n")
    assert dotsync._failed_conditions(conds)  # satır yok -> başarısız
    cfg.write_text("auth sufficient pam_howdy.so\nauth include system-login\n")
    assert dotsync._failed_conditions(conds) == []


def test_status_exposes_default_checked_flag(tmp_path):
    repo = make_repo(tmp_path)
    manifest = json.loads((repo / "manifest.json").read_text())
    manifest["items"][1]["default"] = False  # p: işaretsiz gelsin
    (repo / "manifest.json").write_text(json.dumps(manifest))
    status = {s["id"]: s for s in dotsync.compute_status(
        dotsync.load_manifest(repo), repo, set(), is_pkg_installed=lambda p: False)}
    assert status["p"]["default"] is False
    assert status["a"]["default"] is True


def test_files_item_with_check_fails_if_check_fails_even_if_files_exist(tmp_path):
    repo = make_repo(tmp_path)
    manifest = json.loads((repo / "manifest.json").read_text())
    patched_file = tmp_path / "patched.txt"
    manifest["items"][0]["check"] = [{"file_has": [str(patched_file), "WIDGET_OK"]}]
    (repo / "manifest.json").write_text(json.dumps(manifest))

    # Dosyaların hepsi dest içinde var:
    dest = tmp_path / "home/a"
    (dest / "sub").mkdir(parents=True)
    for rel in ("one.txt", "run.sh", "sub/two.txt"):
        (dest / rel).write_text(REPO_TEXT[rel])  # repo ile aynı içerik

    # Ama check dosyası yok/içermiyor -> missing olmalı:
    s = dotsync.compute_status(dotsync.load_manifest(repo), repo, set())[0]
    assert s["state"] == "missing"
    assert any("WIDGET_OK" in m or "okunamadı" in m for m in s["missing"])

    # Şimdi check koşulu sağlansın -> ok olmalı:
    patched_file.write_text("WIDGET_OK\n")
    s = dotsync.compute_status(dotsync.load_manifest(repo), repo, set())[0]
    assert s["state"] == "ok"


def test_apply_files_item_reapplies_post_when_files_exist_but_check_fails(cli_env, capsys):
    repo = dotsync.repo_dir()
    manifest = json.loads((repo / "manifest.json").read_text())
    target = cli_env / "bar.qml"
    manifest["items"][0]["check"] = [{"file_has": [str(target), "INJECTED"]}]
    manifest["items"][0]["post"] = [f"echo INJECTED > {target}"]
    (repo / "manifest.json").write_text(json.dumps(manifest))

    # Dosyaları yerelde oluştur (böylece 0 dosya kopyalanacak ama post çalışacak):
    dest = Path(manifest["items"][0]["dest"])
    (dest / "sub").mkdir(parents=True, exist_ok=True)
    for rel in ("one.txt", "run.sh", "sub/two.txt"):
        (dest / rel).write_text("x")

    rc = dotsync.main(["apply", "a"])
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert rc == 0
    assert target.read_text().strip() == "INJECTED"
    done = [e for e in out if e.get("event") == "done" and e.get("id") == "a"][0]
    assert done["ok"] is True
    assert done["detail"] == "uygulandı"



def test_sudo_session_runs_plain_sudo_noninteractively(tmp_path):
    """`sudo -n true` ve `sudo cmd` kurulum betiklerinde askpass ile, terminalsiz çalışmalı."""
    import subprocess

    log = tmp_path / "log"
    mock = tmp_path / "realsudo"
    # Sahte sudo: -A ile gelen askpass çıktısı doğru parola değilse reddeder
    mock.write_text(
        "#!/bin/bash\n"
        'if [ "$1" != "-A" ]; then echo "no -A: $*" >> ' + str(log) + '; exit 9; fi\n'
        "shift\n"
        'pw=$("$SUDO_ASKPASS")\n'
        '[ "$pw" = "s3cret" ] || { echo bad-pw >> ' + str(log) + '; exit 1; }\n'
        'echo "ran: $*" >> ' + str(log) + '\n'
        'exec "$@"\n'
    )
    mock.chmod(0o755)
    sess = dotsync.SudoSession("s3cret", str(mock))
    try:
        env = sess.env()
        r = subprocess.run(
            ["bash", "-c", "sudo -n true && sudo echo hello"],
            env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        assert r.returncode == 0, r.stderr
        assert "hello" in r.stdout
        text = log.read_text()
        assert "ran: true" in text and "ran: echo hello" in text
        assert "-n" not in text  # shim -n'yi atar, böylece önbellek/parola gereken yol da işler
        # Yanlış parola reddedilir
        bad = dotsync.SudoSession("wrong", str(mock))
        r2 = subprocess.run(["bash", "-c", "sudo true"], env=bad.env(), capture_output=True, stdin=subprocess.DEVNULL)
        assert r2.returncode != 0
        bad.close()
    finally:
        sess.close()
    assert not sess.dir.exists()


def test_expand_chosen_adds_parents_and_annotate_marks_missing():
    item = {"features": [{"id": "g", "features": [{"id": "x", "pkgs": ["nope-pkg"]}, {"id": "y"}]}, {"id": "z"}]}
    assert dotsync.expand_chosen(item, "all") is None
    assert dotsync.expand_chosen(item, "y,z") == {"g", "y", "z"}
    ann = dotsync._annotate_features(item["features"], lambda p: False)
    assert ann[0]["features"][0]["needs"] == ["nope-pkg"]
    assert "needs" not in ann[0]["features"][1]


def test_feature_paths_limit_copy_and_missing(tmp_path, monkeypatch):
    """Seçilmeyen özelliğin dosyaları kopyalanmaz ve eksik sayılmaz; seçim hatırlanır."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    repo = tmp_path / "repo"
    (repo / "items/a/feat1").mkdir(parents=True)
    (repo / "items/a/core.txt").write_text("c")
    (repo / "items/a/feat1/x.txt").write_text("x")
    (repo / "items/a/other.txt").write_text("o")
    dest = tmp_path / "dest"
    item = {
        "id": "a", "kind": "files", "src": "items/a", "dest": str(dest),
        "features": [
            {"id": "f1", "paths": ["feat1/**"]},
            {"id": "f2", "paths": ["other.txt"]},
        ],
    }
    assert dotsync._file_owner(item, "feat1/x.txt") == "f1"
    assert dotsync._file_owner(item, "core.txt") is None
    copied = dotsync.install_files(item, repo, {"f2"})
    assert sorted(copied) == ["core.txt", "other.txt"]
    assert not (dest / "feat1").exists()
    manifest = {"schema": 1, "items": [item]}
    # seçim kaydı yokken f1 dosyası eksik görünür; kayıttan sonra görünmez
    st = dotsync.compute_status(manifest, repo, set(), lambda p: True, {})
    assert st[0]["state"] == "missing"
    dotsync.save_chosen(tmp_path / "state" / "dotsync", "a", {"f2"})
    assert dotsync.load_chosen(tmp_path / "state" / "dotsync") == {"a": {"f2"}}
    st = dotsync.compute_status(manifest, repo, set(), lambda p: True)
    assert st[0]["state"] == "ok"


def test_extra_files_and_overwrite_and_when(tmp_path):
    repo = tmp_path / "repo"
    (repo / "items/a").mkdir(parents=True)
    (repo / "items/extra").mkdir(parents=True)
    (repo / "items/a/app.sh").write_text("new-app\n")
    (repo / "items/extra/base.lua").write_text("base\n")
    (repo / "items/extra/feat.lua").write_text("feat\n")
    (repo / "items/extra/off.lua").write_text("off\n")
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "app.sh").write_text("old-app\n")

    extra_dest = tmp_path / "hypr"
    item = {
        "id": "a",
        "kind": "files",
        "src": "items/a",
        "dest": str(dest),
        "overwrite": True,
        "executable": ["app.sh"],
        "extra_files": [{"src": "items/extra/base.lua", "dest": str(extra_dest / "base.lua")}],
        "features": [
            {"id": "on", "extra_files": [{"src": "items/extra/feat.lua", "dest": str(extra_dest / "feat.lua")}]},
            {"id": "off", "extra_files": [{"src": "items/extra/off.lua", "dest": str(extra_dest / "off.lua")}]},
        ],
    }
    manifest = {"schema": 1, "items": [item]}
    st = dotsync.compute_status(manifest, repo, set(), lambda p: True, {"a": {"on"}})
    assert st[0]["state"] == "missing"
    assert sorted(st[0]["missing"]) == ["items/extra/base.lua", "items/extra/feat.lua"]

    # Kaydı olmayan, repo'dan farklı app.sh yerelde değiştirilmiş sayılır: `overwrite` bayrağı olsa da
    # yalnızca istenirse üzerine yazılır.
    copied = dotsync.install_files(item, repo, {"on"})
    assert sorted(copied) == ["items/extra/base.lua", "items/extra/feat.lua"]
    assert (dest / "app.sh").read_text() == "old-app\n"
    assert not (extra_dest / "off.lua").exists()
    assert dotsync.install_files(item, repo, {"on"}, overwrite_modified=True) == ["app.sh"]
    assert (dest / "app.sh").read_text() == "new-app\n"
    assert os.access(dest / "app.sh", os.X_OK)

    # `when` koşulu sağlanmıyorsa öğe eksik sayılmaz
    gated = {
        "id": "g",
        "kind": "check",
        "when": [{"exists": str(tmp_path / "no-grub")}],
        "check": [{"exists": str(tmp_path / "missing-theme")}],
        "install": "true",
    }
    st_g = dotsync.compute_status({"schema": 1, "items": [gated]}, repo, set(), lambda p: True)
    assert st_g[0]["state"] == "ok"
    assert st_g[0]["missing"] == []

    # `default_when` sağlanmıyorsa öğe yine görünür ama varsayılan işaretsiz olur
    dw = {
        "id": "dw",
        "kind": "check",
        "default_when": [{"exists": str(tmp_path / "no-grub")}],
        "check": [{"exists": str(tmp_path / "missing-theme")}],
        "install": "true",
    }
    st_dw = dotsync.compute_status({"schema": 1, "items": [dw]}, repo, set(), lambda p: True)
    assert st_dw[0]["state"] == "missing"
    assert st_dw[0]["default"] is False
    (tmp_path / "no-grub").write_text("")
    st_dw2 = dotsync.compute_status({"schema": 1, "items": [dw]}, repo, set(), lambda p: True)
    assert st_dw2[0]["default"] is True



# ------------------------------------------------------------------ güncellemeler


def status_of(capsys, iid):
    capsys.readouterr()
    dotsync.main(["status"])
    data = json.loads(capsys.readouterr().out)
    return {i["id"]: i for i in data["items"]}[iid], data["pending"]


def test_untouched_file_is_offered_as_update_and_updated(cli_env, capsys):
    dotsync.main(["apply", "a"])
    repo = dotsync.repo_dir()
    (repo / "items/a/one.txt").write_text("1-yeni")
    s, pend = status_of(capsys, "a")
    assert s["state"] == "update"
    assert s["updates"] == ["one.txt"] and s["modified"] == []
    assert "a" in pend
    assert dotsync.main(["apply", "--update", "a"]) == 0
    done = [e for e in events(capsys) if e["event"] == "done"][0]
    assert done == {"event": "done", "id": "a", "ok": True, "detail": "1 dosya güncellendi"}
    assert (cli_env / "home/a/one.txt").read_text() == "1-yeni"
    assert status_of(capsys, "a")[0]["state"] == "ok"


def test_locally_modified_file_is_kept_unless_overwrite_is_asked(cli_env, capsys):
    dotsync.main(["apply", "a"])
    repo = dotsync.repo_dir()
    local = cli_env / "home/a/one.txt"
    local.write_text("benim")                      # kullanıcı değiştirdi
    (repo / "items/a/one.txt").write_text("1-yeni")  # repo da değişti
    s, _ = status_of(capsys, "a")
    assert s["state"] == "update" and s["modified"] == ["one.txt"] and s["updates"] == []

    dotsync.main(["apply", "--update", "a"])
    assert local.read_text() == "benim"
    s, pend = status_of(capsys, "a")
    assert s["state"] == "ok" and "a" not in pend   # repo'nun bu hali için bir daha sorulmaz

    (repo / "items/a/one.txt").write_text("1-daha-yeni")
    assert status_of(capsys, "a")[0]["modified"] == ["one.txt"]   # repo yeniden değişti -> sorulur
    dotsync.main(["apply", "--update", "a", "--overwrite-modified", "a"])
    assert local.read_text() == "1-daha-yeni"


def test_files_without_record_are_modified_but_identical_ones_are_adopted(cli_env, capsys):
    dest = cli_env / "home/a"
    (dest / "sub").mkdir(parents=True)
    (dest / "one.txt").write_text("1")        # repo ile aynı, kaydı yok
    (dest / "run.sh").write_text("eski")      # repo'dan farklı, kaydı yok
    (dest / "sub/two.txt").write_text("2")
    s, _ = status_of(capsys, "a")
    assert s["state"] == "update" and s["modified"] == ["run.sh"] and s["updates"] == []
    (dotsync.repo_dir() / "items/a/one.txt").write_text("1-yeni")
    s, _ = status_of(capsys, "a")
    assert s["updates"] == ["one.txt"]        # aynı duran dosyanın parmak izi kaydedilmişti


def test_skip_updates_hides_until_repo_changes_and_post_runs_only_on_change(cli_env, capsys):
    repo = dotsync.repo_dir()
    marker = cli_env / "post-ran"
    manifest = json.loads((repo / "manifest.json").read_text())
    manifest["items"][0]["post"] = [f"echo x >> {marker}"]
    (repo / "manifest.json").write_text(json.dumps(manifest))
    dotsync.main(["apply", "a"])
    marker.unlink()

    (repo / "items/a/one.txt").write_text("1-yeni")
    dotsync.main(["apply", "--skip-updates", "a"])
    s, pend = status_of(capsys, "a")
    assert s["state"] == "ok" and "a" not in pend
    assert (cli_env / "home/a/one.txt").read_text() == "1"

    dotsync.main(["apply", "--update", "a"])     # atlanmış: kopyalanacak bir şey yok
    assert not marker.exists()
    (repo / "items/a/one.txt").write_text("1-daha-yeni")
    dotsync.main(["apply", "--update", "a"])
    assert marker.exists()
    assert (cli_env / "home/a/one.txt").read_text() == "1-daha-yeni"


# ------------------------------------------------------------------ kendi kendini güncelleme


def _setup_client_and_repo(cli_env: Path, repo_py: str = "x = 2\n", client_py: str = "x = 1\n"):
    repo = dotsync.repo_dir()
    client = dotsync.client_dir()
    (repo / "dotsync/ui").mkdir(parents=True, exist_ok=True)
    (repo / "dotsync/dotsync.py").write_text(repo_py)
    (repo / "dotsync/ui/shell.qml").write_text("// yeni ui\n")
    (client / "ui").mkdir(parents=True, exist_ok=True)
    (client / "dotsync.py").write_text(client_py)
    (client / "ui/shell.qml").write_text("// eski ui\n")
    return repo, client


def test_check_self_update_detects_changed_added_removed_and_ignores_pycache(cli_env):
    repo, client = _setup_client_and_repo(cli_env, repo_py="x = 1\n", client_py="x = 1\n")
    (client / "ui/shell.qml").write_text("// yeni ui\n")
    (repo / "dotsync/__pycache__").mkdir()
    (repo / "dotsync/__pycache__/dotsync.cpython-314.pyc").write_bytes(b"\x00")
    (client / "__pycache__").mkdir()
    (client / "__pycache__/old.pyc").write_bytes(b"\x01")

    info = dotsync.check_self_update(repo, client, {})
    assert info["available"] is False
    assert info["files"] == []

    (repo / "dotsync/dotsync.py").write_text("x = 2\n")
    (repo / "dotsync/ui/extra.qml").write_text("// extra\n")
    (client / "ui/stale.qml").write_text("// stale\n")
    info = dotsync.check_self_update(repo, client, {})
    assert info["available"] is True
    assert info["changed"] == ["dotsync.py"]
    assert info["added"] == ["ui/extra.qml"]
    assert info["removed"] == ["ui/stale.qml"]
    assert info["files"] == ["dotsync.py", "ui/extra.qml", "ui/stale.qml"]


def test_self_update_copies_atomically_sets_exec_removes_stale_and_validates_syntax(cli_env):
    repo, client = _setup_client_and_repo(cli_env)
    (repo / "dotsync/ui/extra.qml").write_text("// extra\n")
    (client / "ui/old_dir").mkdir(parents=True)
    (client / "ui/old_dir/stale.qml").write_text("// stale\n")
    (client / "__pycache__").mkdir()
    (client / "__pycache__/dotsync.cpython-314.pyc").write_bytes(b"stale")
    dotsync.skip_self_update(repo)

    # Bozuk sözdizimli repo kodu kurulu istemciyi bozmamalı
    (repo / "dotsync/dotsync.py").write_text("def bozuk(:\n")
    with pytest.raises(dotsync.ManifestError):
        dotsync.self_update(repo, client)
    assert (client / "dotsync.py").read_text() == "x = 1\n"

    # Geçerli kodla güncelleme
    (repo / "dotsync/dotsync.py").write_text("x = 2\n")
    updated = dotsync.self_update(repo, client)
    assert sorted(updated) == ["dotsync.py", "ui/extra.qml", "ui/old_dir/stale.qml", "ui/shell.qml"]
    assert (client / "dotsync.py").read_text() == "x = 2\n"
    assert os.access(client / "dotsync.py", os.X_OK)
    assert (client / "ui/extra.qml").read_text() == "// extra\n"
    assert not (client / "ui/old_dir/stale.qml").exists()
    assert not (client / "ui/old_dir").exists()
    assert not (client / "__pycache__").exists()
    assert dotsync.SELF_SKIP_KEY not in dotsync.load_map(dotsync.state_dir(), "skipped.json")
    assert dotsync.check_self_update(repo, client)["available"] is False


def test_self_update_cli_check_skip_apply_and_reset(cli_env, capsys):
    repo, client = _setup_client_and_repo(cli_env)

    assert dotsync.main(["self-update", "--check"]) == 0
    chk = json.loads(capsys.readouterr().out)
    assert chk["available"] is True
    assert "dotsync.py" in chk["files"]

    dotsync.main(["status"])
    st = json.loads(capsys.readouterr().out)
    assert st["self_update"]["available"] is True

    # Bu sürümü atla -> boot/status gizler, include-skipped/include-declined yine gösterir
    assert dotsync.main(["self-update", "--skip"]) == 0
    capsys.readouterr()
    dotsync.main(["self-update", "--check"])
    assert json.loads(capsys.readouterr().out)["available"] is False
    dotsync.main(["self-update", "--check", "--include-skipped"])
    assert json.loads(capsys.readouterr().out)["available"] is True
    dotsync.main(["status", "--include-declined"])
    assert json.loads(capsys.readouterr().out)["self_update"]["available"] is True

    # reset atlanan kendi güncellemesini de temizler
    dotsync.main(["reset"])
    dotsync.main(["self-update", "--check"])
    assert json.loads(capsys.readouterr().out)["available"] is True

    # Repo değişince atlanmış eski sürümün kilidi açılır
    dotsync.main(["self-update", "--skip"])
    capsys.readouterr()
    (repo / "dotsync/dotsync.py").write_text("x = 3\n")
    dotsync.main(["self-update", "--check"])
    assert json.loads(capsys.readouterr().out)["available"] is True

    # CLI üzerinden uygula
    assert dotsync.main(["self-update"]) == 0
    out = events(capsys)
    assert any(e["event"] == "done" and e["id"] == "dotsync" and e["ok"] for e in out)
    assert (client / "dotsync.py").read_text() == "x = 3\n"

    # Bozuk repo kodu CLI'da ok=False ve çıkış kodu 1 vermeli
    (repo / "dotsync/dotsync.py").write_text("def bozuk(:\n")
    assert dotsync.main(["self-update"]) == 1
    out = events(capsys)
    assert any(e["event"] == "done" and e["id"] == "dotsync" and not e["ok"] for e in out)
    assert (client / "dotsync.py").read_text() == "x = 3\n"


def test_boot_checks_self_update_first_and_reexecs_when_updated(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    repo, client = _setup_client_and_repo(cli_env)
    # Gelecek şema değişikliği simülasyonu: manifest bozuk olsa bile self-update önce açılmalı
    (repo / "manifest.json").write_text(json.dumps({"schema": 99, "items": []}))

    launched = []
    reexeced = []

    def fake_launch(mode, extra_env=None):
        launched.append((mode, extra_env))
        # Kullanıcı arayüzde "Güncelle"ye bastı:
        dotsync.self_update(repo, client)
        return 0

    monkeypatch.setattr(dotsync, "_launch_ui", fake_launch)
    monkeypatch.setattr(dotsync, "_reexec_self", lambda cmd, args: reexeced.append((cmd, args)) or 0)

    assert dotsync.main(["boot"]) == 0
    assert launched == [("self-update", {"DOTSYNC_ORIGIN_MODE": "boot"})]
    assert reexeced == [("boot", ["--no-sync", "--after-self-update"])]


def test_boot_does_not_reexec_when_self_update_dismissed(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    _setup_client_and_repo(cli_env)
    launched = []
    reexeced = []

    monkeypatch.setattr(dotsync, "_launch_ui", lambda mode, extra_env=None: launched.append((mode, extra_env)) or 0)
    monkeypatch.setattr(dotsync, "_reexec_self", lambda cmd, args: reexeced.append((cmd, args)) or 0)

    assert dotsync.main(["boot"]) == 0
    assert launched == [("self-update", {"DOTSYNC_ORIGIN_MODE": "boot"})]
    assert reexeced == []


def test_boot_after_self_update_shows_done_when_nothing_pending_and_normal_ui_when_pending(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    _setup_client_and_repo(cli_env)
    launched = []
    monkeypatch.setattr(dotsync, "_launch_ui", lambda mode, extra_env=None: launched.append((mode, extra_env)) or 0)

    # Bekleyen öğe varken -> normal boot arayüzü (self-update tekrar sorulmaz)
    assert dotsync.main(["boot", "--no-sync", "--after-self-update"]) == 0
    assert launched == [(None, None)]

    # Hiç bekleyen öğe yokken -> "self-updated" sonuç ekranı
    launched.clear()
    dotsync.main(["decline", "a", "p", "c"])
    assert dotsync.main(["boot", "--no-sync", "--after-self-update"]) == 0
    assert launched == [("self-updated", None)]


def test_setup_checks_self_update_first_even_if_skipped_and_reexecs(cli_env, monkeypatch):
    monkeypatch.delenv("DOTSYNC_NO_UI")
    repo, client = _setup_client_and_repo(cli_env)
    dotsync.skip_self_update(repo)  # boot'ta atlanmıştı ama setup'ta yine görünmeli

    launched = []
    reexeced = []

    def fake_launch(mode, extra_env=None):
        launched.append((mode, extra_env))
        dotsync.self_update(repo, client)
        return 0

    monkeypatch.setattr(dotsync, "_launch_ui", fake_launch)
    monkeypatch.setattr(dotsync, "_reexec_self", lambda cmd, args: reexeced.append((cmd, args)) or 0)

    assert dotsync.main(["setup"]) == 0
    assert launched == [("self-update", {"DOTSYNC_ORIGIN_MODE": "setup"})]
    assert reexeced == [("setup", ["--no-sync", "--after-self-update"])]

    # Re-exec sonrası doğrudan setup ekranı açılır
    launched.clear()
    assert dotsync.main(["setup", "--no-sync", "--after-self-update"]) == 0
    assert launched == [("setup", None)]
