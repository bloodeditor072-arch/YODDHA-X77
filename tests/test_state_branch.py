import json
import os
import subprocess
from pathlib import Path

from yoddha.state import StateStore


SCRIPT = Path(__file__).parents[1] / "scripts" / "state_branch.sh"


def _git(*arguments: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _run_state(script_action: str, workspace: Path, state_path: Path) -> None:
    environment = {
        **os.environ,
        "GITHUB_WORKSPACE": str(workspace),
        "STATE_DIRECTORY": str(state_path),
        "STATE_BRANCH": "yoddha-state",
    }
    subprocess.run(
        ["bash", str(SCRIPT), script_action],
        cwd=workspace,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )


def test_state_branch_initializes_commits_and_restores_state(tmp_path):
    remote = tmp_path / "remote.git"
    _git("init", "--bare", str(remote))

    workspace = tmp_path / "runner-one"
    workspace.mkdir()
    _git("init", "--initial-branch=main", cwd=workspace)
    _git("config", "user.name", "test", cwd=workspace)
    _git("config", "user.email", "test@example.invalid", cwd=workspace)
    (workspace / "README.md").write_text("unchanged\n", encoding="utf-8")
    _git("add", "README.md", cwd=workspace)
    _git("commit", "-m", "Initial", cwd=workspace)
    _git("remote", "add", "origin", str(remote), cwd=workspace)
    _git("push", "--set-upstream", "origin", "main", cwd=workspace)

    state_path = workspace / ".state"
    _run_state("load", workspace, state_path)
    store = StateStore(state_path)
    store.record_story({"id": "story-1", "category": "लोककथा"})
    store.update_upload("digest-1", "tiktok", {"status": "uploaded", "publish_id": "post-1"})
    _run_state("save", workspace, state_path)

    remote_state = tmp_path / "state-checkout"
    _git("clone", "--branch", "yoddha-state", str(remote), str(remote_state))
    assert json.loads((remote_state / "history.json").read_text(encoding="utf-8")) == [
        {"id": "story-1", "category": "लोककथा"}
    ]
    assert json.loads((remote_state / "uploads.json").read_text(encoding="utf-8")) == {
        "digest-1": {
            "tiktok": {"status": "uploaded", "publish_id": "post-1"}
        }
    }

    workspace_two = tmp_path / "runner-two"
    workspace_two.mkdir()
    _git("init", "--initial-branch=main", cwd=workspace_two)
    _git("remote", "add", "origin", str(remote), cwd=workspace_two)
    restored_state = workspace_two / ".state"
    _run_state("load", workspace_two, restored_state)
    restored = StateStore(restored_state)
    assert restored.history() == store.history()
    assert restored.uploads() == store.uploads()
