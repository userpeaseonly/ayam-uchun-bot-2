import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


TOOLS = ("pdfinfo", "pdftotext", "pdftoppm", "ffmpeg", "ffprobe")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci_dependencies.sh"


@pytest.fixture
def ci_tools(tmp_path):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    trace = tmp_path / "apt.jsonl"
    (binaries / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (binaries / "apt-get").write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['APT_TRACE'], 'a') as log:\n"
        "    log.write(json.dumps(args) + '\\n')\n"
        "stage = 'install' if 'install' in args else 'update'\n"
        "if os.environ.get('APT_FAIL_STAGE') == stage: sys.exit(42)\n"
        "if stage == 'install' and not os.environ.get('APT_SKIP_TOOLS'):\n"
        "    groups = {'poppler-utils': ['pdfinfo', 'pdftotext', 'pdftoppm'], 'ffmpeg': ['ffmpeg', 'ffprobe']}\n"
        "    for package, tools in groups.items():\n"
        "        if package not in args: continue\n"
        "        for tool in tools:\n"
        "            path = Path(os.environ['PATH']) / tool\n"
        "            path.write_text('#!/bin/bash\\nexit 0\\n')\n"
        "            path.chmod(0o755)\n"
    )
    for binary in binaries.iterdir():
        binary.chmod(0o755)
    env = dict(os.environ, PATH=str(binaries), APT_TRACE=str(trace))

    def run(present=TOOLS, **overrides):
        for tool in present:
            path = binaries / tool
            path.write_text("#!/bin/bash\nexit 0\n")
            path.chmod(0o755)
        result = subprocess.run(
            [shutil.which("bash"), str(SCRIPT)],
            env=dict(env, **overrides), capture_output=True, text=True, timeout=10,
        )
        calls = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
        return result, calls

    return run


def test_preinstalled_tools_skip_apt_entirely(ci_tools):
    result, calls = ci_tools()
    assert result.returncode == 0, result.stderr
    assert calls == []


@pytest.mark.parametrize(("present", "packages"), [
    (("ffmpeg", "ffprobe"), ["poppler-utils"]),
    (("pdfinfo", "pdftotext", "pdftoppm", "ffmpeg"), ["ffmpeg"]),
    ((), ["poppler-utils", "ffmpeg"]),
])
def test_only_missing_packages_are_installed_with_bounded_downloads(ci_tools, present, packages):
    result, calls = ci_tools(present)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 2
    assert calls[0][-1] == "update"
    assert calls[1][-len(packages):] == packages
    assert "--no-install-recommends" in calls[1]
    for call in calls:
        assert "Acquire::Retries=3" in call
        assert "Acquire::http::Timeout=30" in call
        assert "Acquire::https::Timeout=30" in call


def test_apt_failure_stops_before_install(ci_tools):
    result, calls = ci_tools((), APT_FAIL_STAGE="update")
    assert result.returncode == 42
    assert len(calls) == 1


def test_successful_install_cannot_hide_missing_tools(ci_tools):
    result, calls = ci_tools((), APT_SKIP_TOOLS="1")
    assert len(calls) == 2
    assert result.returncode == 1
    assert "Required CI tool is still missing: pdfinfo" in result.stderr
