import json

import pytest
from common import paths


@pytest.fixture
def root(tmp_path):
    """저장소(또는 번들) 루트를 흉내 낸 임시 폴더."""
    (tmp_path / "VERSION").write_text("1.0.0-beta.1\n", encoding="utf-8")
    return tmp_path


def _bundle(root, version="1.0.0-beta.1"):
    (root / paths.BUNDLE_MARKER).write_text(json.dumps({"version": version}), encoding="utf-8")


def test_a_development_checkout_has_no_data_dir_so_apps_keep_their_own_folders(root) -> None:
    assert paths.bundle_info(root) is None
    assert paths.data_dir(root, {}) is None


def test_a_release_bundle_keeps_data_in_local_app_data_and_does_not_create_it(root, tmp_path) -> None:
    _bundle(root)
    local = tmp_path / "local"

    folder = paths.data_dir(root, {"LOCALAPPDATA": str(local)})

    assert folder == local / "whatever.log"
    assert not local.exists()  # 조회만 한다 — 앱 모듈이 import될 때 불려서, 여기서 만들면 status·--version도 폴더를 만든다


def test_the_environment_variable_overrides_both_shapes(root, tmp_path) -> None:
    target = tmp_path / "elsewhere"
    assert paths.data_dir(root, {paths.DATA_DIR_ENV: str(target)}) == target
    _bundle(root)
    assert paths.data_dir(root, {paths.DATA_DIR_ENV: str(target), "LOCALAPPDATA": str(tmp_path)}) == target


def test_a_relative_data_dir_is_resolved_against_the_install_folder_not_the_working_directory(root, tmp_path, monkeypatch) -> None:
    """작업 디렉터리를 기준으로 하면 프로세스마다 다른 폴더(= 다른 DB)를 가리킨다. 설치 폴더는 모든 프로세스에 같다."""
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.chdir(other)

    folder = paths.data_dir(root, {paths.DATA_DIR_ENV: "data"})

    assert folder == root / "data"
    monkeypatch.chdir(tmp_path)
    assert paths.data_dir(root, {paths.DATA_DIR_ENV: "data"}) == folder  # 어디서 불러도 같다


def test_a_bundle_without_local_app_data_still_gets_a_stable_standard_location(root) -> None:
    """import가 실패하면 status·uninstall도 못 쓴다 — 실패시키지 않고 모든 프로세스가 같은 표준 위치를 쓴다."""
    _bundle(root)

    folder = paths.data_dir(root, {})

    assert folder is not None and folder.name == paths.APP_FOLDER_NAME and folder.parent.name == "Local"


@pytest.mark.parametrize("content", ["not json", "[1, 2]", ""])
def test_a_broken_marker_is_not_a_bundle(root, content) -> None:
    (root / paths.BUNDLE_MARKER).write_text(content, encoding="utf-8")

    assert paths.bundle_info(root) is None


def test_data_path_uses_the_legacy_folder_in_development(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(paths, "data_dir", lambda *a, **k: None)

    assert paths.data_path(tmp_path / "apps" / "hub", "goals.db") == tmp_path / "apps" / "hub" / "goals.db"
    assert paths.data_path(tmp_path / "apps" / "hub", "hub.log", subdir="logs") == tmp_path / "apps" / "hub" / "hub.log"


def test_data_path_puts_logs_in_a_subfolder_and_databases_at_the_top_when_deployed(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(paths, "data_dir", lambda *a, **k: tmp_path / "data")

    assert paths.data_path(tmp_path / "legacy", "goals.db") == tmp_path / "data" / "goals.db"
    log = paths.data_path(tmp_path / "legacy", "hub.log", subdir="logs")
    assert log == tmp_path / "data" / "logs" / "hub.log"
    assert not (tmp_path / "data").exists()  # 경로만 정한다


def test_every_app_resolves_the_shared_files_to_the_same_place(monkeypatch, tmp_path) -> None:
    """hub는 recorder.db와 sync.db를, 동기화 에이전트는 goals.db를 앱 경계를 넘어 연다. 배포 모양에서 어긋나면 서로 다른 DB를 보게 된다."""
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(tmp_path))
    import importlib

    import hub.__main__ as hub_main
    import notifier.__main__ as notifier_main
    import recorder.__main__ as recorder_main
    import sync_agent.__main__ as sync_main

    for module in (recorder_main, hub_main, sync_main, notifier_main):
        importlib.reload(module)
    try:
        recorder_db = tmp_path / "recorder.db"
        assert recorder_main.DEFAULT_DB_PATH == hub_main.DEFAULT_DB_PATH == recorder_db
        assert sync_main.DEFAULT_RECORDER_DB == notifier_main.DEFAULT_RECORDER_DB == recorder_db
        goals_db = tmp_path / "goals.db"
        assert hub_main.DEFAULT_GOALS_DB_PATH == sync_main.DEFAULT_GOALS_DB == notifier_main.DEFAULT_GOALS_DB == goals_db
        assert hub_main.DEFAULT_SYNC_DB_PATH == sync_main.DEFAULT_STATE_PATH == tmp_path / "sync.db"
        assert hub_main.DEFAULT_LOG_PATH == tmp_path / "logs" / "hub.log"
    finally:
        monkeypatch.undo()
        for module in (recorder_main, hub_main, sync_main, notifier_main):
            importlib.reload(module)


def test_shared_databases_stay_in_their_owning_app_folder_in_development(monkeypatch) -> None:
    """개발 모양에서는 공용 DB가 예전처럼 그 DB를 쓰는 앱 폴더에 있다(옮기면 개발 중이던 기록·목표가 안 보인다)."""
    monkeypatch.setattr(paths, "data_dir", lambda *a, **k: None)
    apps = paths.install_root() / "apps"

    assert paths.recorder_db_path() == apps / "recorder" / "recorder.db"
    assert paths.goals_db_path() == apps / "hub" / "goals.db"
    assert paths.sync_db_path() == apps / "sync" / "sync.db"
    assert paths.notifier_heartbeat_path() == apps / "notifier" / "notifier.heartbeat"


def test_version_comes_from_the_marker_in_a_bundle_and_is_marked_dev_otherwise(root) -> None:
    assert paths.version(root) == "1.0.0-beta.1 (개발)"
    _bundle(root, "2.0.0")
    assert paths.version(root) == "2.0.0"


def test_version_survives_a_missing_file(tmp_path) -> None:
    assert paths.version(tmp_path) == "알 수 없음"

