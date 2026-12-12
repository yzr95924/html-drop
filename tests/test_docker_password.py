"""Static checks for Docker deployment, release gates and credentials."""
import subprocess
from pathlib import Path

from agent_html_drop._version import VERSION


ROOT = Path(__file__).resolve().parent.parent


def test_compose_profiles_are_separate_and_safe():
    # goal: production is HTTPS/loopback; demo is the only insecure profile
    # case: both Compose files
    # checks: required password, pinned image, secure production defaults
    production = (ROOT / "docker-compose.yaml").read_text(encoding="utf-8")
    demo = (ROOT / "docker-compose.demo.yaml").read_text(encoding="utf-8")
    for text in (production, demo):
        assert 'AGENT_HTML_DROP_PASSWORD: "${AGENT_HTML_DROP_PASSWORD:?' in text
        assert "AGENT_HTML_DROP_PASSWORD=" not in text.split("environment:", 1)[1]

    assert '"127.0.0.1:8765:8765"' in production
    assert 'ALLOW_INSECURE_ANNOTATIONS: "0"' in production
    assert 'ALLOW_INSECURE_ANNOTATIONS: "1"' not in production
    assert '"${PUBLIC_BASE_URL:?set PUBLIC_BASE_URL' in production
    assert "\n    build:" not in production
    assert "ghcr.io/yzr95924/agent-html-drop:{}".format(VERSION) in production
    assert ":v{}".format(VERSION) not in production

    assert "plain HTTP" in demo
    assert 'ALLOW_INSECURE_ANNOTATIONS: "1"' in demo
    assert '"${AGENT_HTML_DROP_PORT:-8765}:8765"' in demo


def test_deployment_docs_cover_env_quoting_and_ignore():
    # goal: a legal Compose password is not rewritten or committed
    # case: README setup and repository ignore rules
    # checks: single-quoted example, demo file and .env ignored
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "AGENT_HTML_DROP_PASSWORD='your-personal-password'" in readme
    assert "含 $ 的密码必须用单引号" in readme
    assert "docker-compose.demo.yaml" in readme
    assert "\n.env\n" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_release_gates_run_tests_and_real_smoke():
    # goal: publishing cannot happen with red tests or a read-only smoke
    # case: release workflow and container smoke script
    # checks: pytest precedes build-push; smoke covers write/restart/rotation
    workflow = (ROOT / ".github" / "workflows" / "release-image.yml").read_text(
        encoding="utf-8"
    )
    publish_at = workflow.index("docker/build-push-action")
    assert workflow.index("pytest") < publish_at
    assert workflow.index("pre-publish container smoke") < publish_at
    assert workflow.index("post-publish smoke") > publish_at
    smoke = (ROOT / "scripts" / "docker-smoke.sh").read_text(encoding="utf-8")
    for marker in (
        "-X PUT",
        "/annotations",
        "docker restart",
        "SMOKE_PASSWORD_NEW",
        "WORK_DIR",
    ):
        assert marker in smoke
    assert "> \"${DATA_DIR}/upload.html\"" not in smoke


def test_entrypoint_requires_password_without_logging_or_persisting_it():
    # goal: container bootstrap never invents or records a credential
    # case: entrypoint source and shell parser
    # checks: env validation remains, no token generation/logging, valid shell
    text = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "password_from_env" in text
    assert "PASSWORD_ENV" in text
    assert "secrets.token_hex" not in text
    assert "bearer token:" not in text
    assert "cfg.token" not in text
    result = subprocess.run(
        ["sh", "-n", str(ROOT / "docker" / "entrypoint.sh")],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr