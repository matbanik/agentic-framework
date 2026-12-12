"""Tests for the registry home of ``slug_setup`` in ``tools/delivery_rehearsal.py`` (AC-1186.5).

``slug_setup`` finds the slug script and the compiled registry in the registry home. The
order is exclusive: a ``--registry`` file names its folder as the home; else
``AGENT_MODEL_REGISTRY`` (a ``.json``, ``.yaml`` or ``.yml`` file names its folder, and a
``.json`` file is the registry; any other value is the home); else
``AGENT_MODEL_REGISTRY_HOME``; else the ``.agent`` folder of ``USERPROFILE`` (else ``HOME``).
A configured home or file that is missing is ``model_slugs_setup``, even when a later step
would resolve, and a sibling ``main.parent / ".agent"`` alone is never used. Each test works
on folders under ``tmp_path`` only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.delivery_rehearsal import RehearseFail, slug_setup

ENV_KEYS = ("AGENT_MODEL_REGISTRY", "AGENT_MODEL_REGISTRY_HOME", "USERPROFILE", "HOME")
SCRIPT = Path("tools") / "check_model_slugs.py"
REGISTRY = "model-registry.json"


def _home(folder: Path, *, script: bool = True, registry: bool = True) -> Path:
    """A registry home with the slug script and the compiled registry."""
    (folder / "tools").mkdir(parents=True, exist_ok=True)
    if script:
        (folder / SCRIPT).write_text("raise SystemExit(0)\n", encoding="utf-8")
    if registry:
        (folder / REGISTRY).write_text('{"a10t": "fixture"}\n', encoding="utf-8")
    return folder


@pytest.fixture
def main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A main tree folder; the four lookup variables are unset."""
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    folder = tmp_path / "main"
    folder.mkdir()
    return folder


def _refused(main: Path, registry: str | None) -> list[str]:
    with pytest.raises(RehearseFail) as caught:
        slug_setup(main, registry)
    return caught.value.tokens()


def test_f2p_1186_5_registry_file_names_its_folder(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = _home(tmp_path / "named")
    other = _home(tmp_path / "other")
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(other))
    script, registry = slug_setup(main, str(named / REGISTRY))
    assert script == named / SCRIPT
    assert registry == named / REGISTRY


def test_f2p_1186_5_missing_registry_file_does_not_fall_through(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = _home(tmp_path / "named", registry=False)
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(_home(tmp_path / "other")))
    assert _refused(main, str(named / REGISTRY)) == ["rehearse_fail:0:model_slugs_setup"]


def test_f2p_1186_5_registry_file_without_script_does_not_fall_through(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = _home(tmp_path / "named", script=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    _home(tmp_path / "user" / ".agent")
    assert _refused(main, str(named / REGISTRY)) == ["rehearse_fail:0:model_slugs_setup"]


def test_f2p_1186_5_env_json_file_is_the_registry(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path / "env", registry=False)
    compiled = home / "compiled.json"
    compiled.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_MODEL_REGISTRY", str(compiled))
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(_home(tmp_path / "other")))
    script, registry = slug_setup(main, None)
    assert script == home / SCRIPT
    assert registry == compiled


@pytest.mark.parametrize("name", ["model-registry.yaml", "model-registry.yml"])
def test_f2p_1186_5_env_yaml_file_names_its_folder(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    home = _home(tmp_path / "env")
    monkeypatch.setenv("AGENT_MODEL_REGISTRY", str(home / name))
    script, registry = slug_setup(main, None)
    assert script == home / SCRIPT
    assert registry == home / REGISTRY


def test_f2p_1186_5_env_other_value_is_the_home(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _home(tmp_path / "env-home")
    monkeypatch.setenv("AGENT_MODEL_REGISTRY", str(home))
    script, registry = slug_setup(main, None)
    assert script == home / SCRIPT
    assert registry == home / REGISTRY


def test_f2p_1186_5_missing_env_home_does_not_fall_through(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_MODEL_REGISTRY", str(tmp_path / "absent"))
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(_home(tmp_path / "shared")))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    _home(tmp_path / "user" / ".agent")
    assert _refused(main, None) == ["rehearse_fail:0:model_slugs_setup"]


def test_f2p_1186_5_shared_home_is_next(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = _home(tmp_path / "shared")
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(shared))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    _home(tmp_path / "user" / ".agent")
    script, registry = slug_setup(main, None)
    assert script == shared / SCRIPT
    assert registry == shared / REGISTRY


def test_f2p_1186_5_missing_shared_home_does_not_fall_through(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_MODEL_REGISTRY_HOME", str(tmp_path / "absent"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    _home(tmp_path / "user" / ".agent")
    assert _refused(main, None) == ["rehearse_fail:0:model_slugs_setup"]


def test_f2p_1186_5_userprofile_agent_folder(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _home(tmp_path / "user" / ".agent")
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    monkeypatch.setenv("HOME", str(tmp_path / "posix"))
    _home(tmp_path / "posix" / ".agent")
    script, registry = slug_setup(main, None)
    assert script == user / SCRIPT
    assert registry == user / REGISTRY


def test_f2p_1186_5_home_when_no_userprofile(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    posix = _home(tmp_path / "posix" / ".agent")
    monkeypatch.setenv("HOME", str(tmp_path / "posix"))
    script, registry = slug_setup(main, None)
    assert script == posix / SCRIPT
    assert registry == posix / REGISTRY


def test_f2p_1186_5_sibling_agent_folder_is_never_used(
    main: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _home(main.parent / ".agent")
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    assert _refused(main, None) == ["rehearse_fail:0:model_slugs_setup"]


def test_f2p_1186_5_no_home_at_all(main: Path) -> None:
    _home(main.parent / ".agent")
    assert _refused(main, None) == ["rehearse_fail:0:model_slugs_setup"]
