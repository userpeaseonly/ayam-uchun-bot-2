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
    # Simulate process timeouts deterministically, without sleeping or root APT.
    (binaries / "timeout").write_text('#!/bin/bash\nshift 3\nexec "$@"\n')
    for tool in ("mkdir", "mktemp", "rm"):
        (binaries / tool).symlink_to(shutil.which(tool))
    (binaries / "apt-get").write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "source = next(arg.split('=', 1)[1] for arg in args if arg.startswith('Dir::Etc::sourcelist='))\n"
        "with open(os.environ['APT_TRACE'], 'a') as log:\n"
        "    log.write(json.dumps({'args': args, 'sources': Path(source).read_text()}) + '\\n')\n"
        "stage = 'download' if '--download-only' in args else 'install' if 'install' in args else 'update'\n"
        "if os.environ.get('APT_FAIL_STAGE') == stage: sys.exit(42)\n"
        "once = Path(os.environ['APT_TRACE'] + '.failed-once')\n"
        "if os.environ.get('APT_FAIL_ONCE') == stage and not once.exists():\n"
        "    once.touch()\n"
        "    sys.exit(124)\n"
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
        if not binary.is_symlink():
            binary.chmod(0o755)
    env = dict(os.environ, PATH=str(binaries), APT_TRACE=str(trace),
               RUNNER_TEMP=str(tmp_path), CI_UBUNTU_CODENAME="noble",
               CI_APT_CACHE_DIR=str(tmp_path / "cached packages"))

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
    assert len(calls) == 3
    assert calls[0]["args"][-1] == "update"
    assert "--download-only" in calls[1]["args"]
    assert "--no-download" in calls[2]["args"]
    assert calls[2]["args"][-len(packages):] == packages
    assert "--no-install-recommends" in calls[2]["args"]
    for call in calls:
        args = call["args"]
        assert "Acquire::Retries=2" in args
        assert "Acquire::http::Timeout=20" in args
        assert "Acquire::https::Timeout=20" in args
        assert "Dir::Etc::sourceparts=-" in args
        assert "APT::Keep-Downloaded-Packages=true" in args
        assert "APT::Update::Error-Mode=any" in args
        assert "https://archive.ubuntu.com/ubuntu" in call["sources"]
        assert "https://security.ubuntu.com/ubuntu" in call["sources"]
        assert "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg" in call["sources"]
        assert "azure" not in call["sources"]
        assert "noble noble-updates" in call["sources"]


def test_apt_failure_stops_before_install(ci_tools):
    result, calls = ci_tools((), APT_FAIL_STAGE="update")
    assert result.returncode == 1
    assert len(calls) == 2
    assert all(call["args"][-1] == "update" for call in calls)
    assert "both official mirrors" in result.stderr


def test_successful_install_cannot_hide_missing_tools(ci_tools):
    result, calls = ci_tools((), APT_SKIP_TOOLS="1")
    assert len(calls) == 3
    assert result.returncode == 1
    assert "Required CI tool is still missing: pdfinfo" in result.stderr


@pytest.mark.parametrize("stage", ["update", "download"])
def test_transient_timeout_recovers_through_alternate_mirror(ci_tools, stage):
    result, calls = ci_tools((), APT_FAIL_ONCE=stage)
    assert result.returncode == 0, result.stderr
    assert "https://archive.ubuntu.com/ubuntu" in calls[0]["sources"]
    assert "https://us.archive.ubuntu.com/ubuntu" in calls[-1]["sources"]
    installs = [call for call in calls if "--no-download" in call["args"]]
    assert len(installs) == 1
    assert len({arg for call in calls for arg in call["args"] if arg.startswith("Dir::Cache::archives=")}) == 1


def test_repeated_download_failure_never_starts_install(ci_tools):
    result, calls = ci_tools((), APT_FAIL_STAGE="download")
    assert result.returncode == 1
    assert len(calls) == 4
    assert not any("--no-download" in call["args"] for call in calls)


def test_failed_offline_install_is_not_retried(ci_tools):
    result, calls = ci_tools((), APT_FAIL_STAGE="install")
    assert result.returncode == 42
    assert len(calls) == 3
    assert "--no-download" in calls[-1]["args"]


def test_invalid_release_cannot_change_apt_source_file(ci_tools):
    result, calls = ci_tools((), CI_UBUNTU_CODENAME="noble\nTrusted: yes")
    assert result.returncode == 1
    assert calls == []
    assert "Invalid Ubuntu release name" in result.stderr
