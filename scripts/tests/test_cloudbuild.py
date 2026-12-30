"""cloudbuild.yaml runs what .github/workflows/ci.yml runs, and can neither publish nor deploy anything."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
BUILD_TEXT = (ROOT / "cloudbuild.yaml").read_text(encoding="utf-8")
BUILD = yaml.safe_load(BUILD_TEXT)
STEPS = {s["id"]: s for s in BUILD["steps"]}


def script(name):
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    text = "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in text.splitlines())   # a comment runs nothing
    return " ".join(text.replace("\\\n", " ").split())


CHECKS, STACK = script("cloudbuild_checks.sh"), script("cloudbuild_stack.sh")

# How a line of ci.yml looks in the build, where it is not the same text. "" = nothing to run, with the reason.
SAME_AS = {
    "sudo apt-get install -y --no-install-recommends fonts-dejavu-core fonts-liberation fonts-freefont-ttf":
        "apt git fonts-dejavu-core fonts-liberation fonts-freefont-ttf",
    "pip install -r ml/requirements-dev.txt": "pip install -q -r ml/requirements-dev.txt pip-audit==2.10.1",
    "pip install -r requirements.txt": "",                      # part of requirements-dev.txt
    "python -m pip install --quiet pip-audit==2.10.1": "pip-audit==2.10.1",
    "docker compose up -d --build --wait --wait-timeout 300": "demo up -d --build --wait --wait-timeout 300",
    "curl -fsS http://localhost:3000/health": ":3000/health",
    "curl -fsS http://localhost:8000/health": ":8000/health",
    "curl -fsS -o /dev/null http://localhost:3001/": ":3001/",
    "curl -fsS http://localhost:3000/auth/config": ":3000/auth/config",
    "img=$(docker compose images -q ml)": "$(demo images -q ml)",
    'docker run --rm --network none "$img" agrimate plan samples/synthetic-card-3-p2o5.jpg --area 1 --unit acre':
        'docker run --rm --network none "$(demo images -q ml)" agrimate plan samples/synthetic-card-3-p2o5.jpg'
        " --area 1 --unit acre",
    'npm install --no-save --no-audit --no-fund --prefix "$RUNNER_TEMP/pw" playwright@1.63.0 axe-core@4.14.1':
        "npm install --no-save --no-audit --no-fund --prefix /pw playwright@1.63.0 axe-core@4.14.1",
    '"$RUNNER_TEMP/pw/node_modules/.bin/playwright" install --with-deps chromium': "playwright:v1.63.0-noble@sha256:",
    'python3 -m venv "$RUNNER_TEMP/pyw"': "",                   # the browser image's own Python
    '"$RUNNER_TEMP/pyw/bin/pip" install -q playwright==1.65.3': "playwright==1.65.3",
    '"$RUNNER_TEMP/pyw/bin/python" -m playwright install chromium': "playwright/python:v1.65.3-noble@sha256:",
    'AGRIMATE_PROJECT="$(basename "$GITHUB_WORKSPACE")" BUILD=0 PYTHON="$RUNNER_TEMP/pyw/bin/python" bash scripts/demo/run_demo.sh':
        "BUILD=0 PYTHON=\"$work/python\" bash scripts/demo/run_demo.sh",
    "docker compose logs --no-color --tail 200": "demo logs --no-color --tail 200",
    "docker compose down -v": "demo down -v",
}


def ci_commands():
    for job, body in CI["jobs"].items():
        for step in body["steps"]:
            for line in step.get("run", "").replace("\\\n", " ").splitlines():
                line = " ".join(re.sub(r"\s+#.*", "", line).split())
                if line:
                    yield job, line


def test_every_command_of_ci_runs_in_the_build():
    commands = list(ci_commands())
    assert len(commands) > 35
    missing = [f"{job}: {line}" for job, line in commands
               if SAME_AS.get(line, line) not in (STACK if job == "stack" else CHECKS)]
    assert not missing, "add these to scripts/cloudbuild_*.sh:\n" + "\n".join(missing)
    assert not SAME_AS.keys() - {line for _, line in commands}, "no longer in ci.yml, delete from SAME_AS"


def test_every_check_is_a_step_and_a_failing_one_fails_the_build():
    for part in ("api", "web", "reader"):
        assert STEPS[part]["args"] == ["scripts/cloudbuild_checks.sh", part]
    assert STEPS["stack"]["args"] == ["scripts/cloudbuild_stack.sh"]
    assert set(STEPS) == {"node", "api", "web", "reader", "stack"}
    assert not any("allowFailure" in s or "allowExitCodes" in s for s in STEPS.values())


def test_checks_run_on_the_versions_that_ship():
    base = re.search(r"^FROM (\S+)", (ROOT / "ml/Dockerfile").read_text(encoding="utf-8"), re.M).group(1)
    assert STEPS["reader"]["name"] == base
    database = (ROOT / "db/Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM postgres:(\d+)-", database, re.M).group(1) == re.match(r"postgres:(\d+)-", STEPS["api"]["name"]).group(1)
    for name in ("backend", "frontend"):
        node = re.search(r"NODE_IMAGE=node:(\d+)-", (ROOT / name / "Dockerfile").read_text(encoding="utf-8")).group(1)
        assert STEPS["web"]["name"].startswith(f"node:{node}-") and STEPS["node"]["name"] == STEPS["web"]["name"]


def test_every_image_of_the_production_file_is_scanned():
    services = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))["services"]
    assert all("build" in s and "image" not in s for s in services.values()), "an image we pull is not scanned"
    scanned = re.search(r'scan_images\.sh "\$id"-prod-\{([a-z,]+)\}', STACK).group(1)
    assert set(scanned.split(",")) == set(services)


def test_the_build_can_publish_nothing_and_has_no_secret():
    assert set(BUILD) == {"steps", "options", "timeout"}    # no images, artifacts, secrets or service account
    assert BUILD["options"] == {"logging": "CLOUD_LOGGING_ONLY"}
    for name, step in STEPS.items():
        assert "secretEnv" not in step
        assert name == "stack" or "@sha256:" in step["name"], f"{name} is not pinned"
    for text in (CHECKS, STACK):
        assert not re.search(r"\bgcloud\b|\bgsutil\b|docker push|docker login|npm publish|git push", text)
