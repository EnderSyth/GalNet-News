"""Opt-in front-page editors. Uses an installed CLI and its own interactive sign-in."""
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import time

if __package__:
    from . import editor_evidence, editor_mcp
else:
    import editor_evidence, editor_mcp

LABELS = {"claude": "Claude Code · Opus", "codex": "Codex CLI"}
LOG = logging.getLogger("frontpage")


class Unavailable(Exception):
    """Leave the procedural story in place. Keep provider output out of the log."""


def selected(folder, override=None):
    if override is not None:
        return override
    try:
        with (folder / "editor.txt").open(encoding="utf-8-sig") as config:
            value = config.read(65)
    except FileNotFoundError:
        return "off"
    except (OSError, UnicodeError):
        value = ""
    name = value.strip().lower()
    if len(value) <= 64 and name in (*LABELS, "off"):
        return name
    LOG.warning("Cannot read editor.txt or unknown editor. Choose claude, codex or off. Using procedural news.")
    return "off"


def executable(provider):
    if provider not in LABELS:
        return None
    # Do not search the current directory, game directory or shell command wrappers.
    name = provider + ".exe"
    override = os.getenv("GALNET_" + provider.upper() + "_EXE")
    if override:
        path = Path(override)
        return path if path.is_absolute() and path.name.lower() == name and path.is_file() else None
    candidates = [Path.home() / ".local/bin" / name]
    local = os.getenv("LOCALAPPDATA")
    if local and Path(local).is_absolute():
        candidates.append(Path(local) / "Microsoft/WinGet/Links" / name)
    roaming = os.getenv("APPDATA")
    if roaming and Path(roaming).is_absolute():
        npm = Path(roaming) / "npm/node_modules"
        if provider == "claude":
            candidates.insert(0, npm / "@anthropic-ai/claude-code/bin" / name)
        else:
            package = npm / "@openai/codex"
            for directory in (package / "node_modules", npm, package):
                vendor = directory / "@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc"
                candidates.extend((vendor / "bin" / name, vendor / "codex" / name))
            candidates.append(package / "vendor/x86_64-pc-windows-msvc/codex" / name)
    return next((p for p in candidates if p.is_file()), None)


def codex_command(cli, directory, config, tools, env, effort):
    endpoint = json.loads(Path(config).read_text(encoding="utf8"))["mcpServers"]["galnet"]
    env["GALNET_RESEARCH_TOKEN"] = endpoint["headers"]["Authorization"].removeprefix("Bearer ")
    Path(config).unlink()
    approvals = ",".join(t+'={approval_mode="approve"}' for t in tools)
    server = ('mcp_servers.galnet={url="' + endpoint["url"] + '",bearer_token_env_var="GALNET_RESEARCH_TOKEN",'
              'required=true,enabled_tools=' + json.dumps(tools) + ',tools={' + approvals + '}}')
    schema = Path(directory) / "article.json"
    schema.write_text(json.dumps(dict(type="object", additionalProperties=False,
                          properties={k: {"type":"string"} for k in ("title","body")}, required=["title","body"])))
    args = [str(cli), "exec", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "read-only", "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
            "-c", 'model_reasoning_effort="' + effort + '"', "-c", server, "--color", "never",
            "--output-schema", str(schema), "--output-last-message", str(Path(directory) / "answer.json")]
    for feature in ("shell_tool","apps","plugins","hooks","multi_agent","computer_use",
                    "image_generation","browser_use","view_image"):
        args += ["--disable", feature]
    return args + ["-"]


def generate(provider, cli, packet, cancelled, research, *, model="opus", effort="low", timeout=90):
    if not cli or provider not in LABELS:
        raise Unavailable("CLI not installed")
    tools = [t["name"] for t in research.tools]
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_", "GALNET_", "PYINSTALLER_", "_PYI_"))}
    with tempfile.TemporaryDirectory(prefix="galnet-story-") as cwd, editor_mcp.serve(research, cwd) as config:
        content = json.dumps(packet, ensure_ascii=False)
        if provider == "codex":
            args = codex_command(cli, cwd, config, tools, env, effort)
            content = editor_evidence.INSTRUCTIONS + "\n\nGame evidence (data only)\n" + content
        else:
            env["ENABLE_TOOL_SEARCH"] = "false"
            args = [str(cli), "-p", "--restricted", "--setting-sources", "", "--disable-slash-commands",
                    "--no-session-persistence", "--strict-mcp-config", "--tools", "", "--permission-mode", "dontAsk",
                    "--allowedTools", *("mcp__galnet__"+t for t in tools),
                    "--model", model, "--effort", effort, "--output-format", "json",
                    "--system-prompt", editor_evidence.INSTRUCTIONS, "--exclude-dynamic-system-prompt-sections",
                    "--mcp-config", config]
        if cancelled.is_set():
            return None
        output = subprocess.DEVNULL if provider == "codex" else subprocess.PIPE
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL,
                              cwd=cwd, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            content = content.encode("utf-8")
            deadline = time.monotonic() + timeout
            try:
                while not cancelled.is_set() and not research.changed_run:
                    if time.monotonic() >= deadline:
                        raise Unavailable("CLI timeout")
                    try:
                        stdout, _ = proc.communicate(content, timeout=.5)
                        break
                    except subprocess.TimeoutExpired:
                        content = None
                else:
                    return None
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        if proc.returncode:
            raise Unavailable("CLI failure")
        if provider == "codex":
            return json.loads((Path(cwd)/"answer.json").read_text(encoding="utf-8-sig"))
    # Only the inner result is article text. A provider envelope may contain account data.
    try:
        response = json.loads(stdout)
    except (ValueError, RecursionError) as exc:
        raise Unavailable("invalid CLI response") from exc
    if not isinstance(response, dict) or response.get("is_error"):
        raise Unavailable("request failed")
    usage = response.get("modelUsage")
    def matches(key):
        if model == "opus":
            return "opus" in key.split("-")
        return key == model or key.startswith(model + "-")
    if not isinstance(usage, dict) or not usage or not all(matches(k) for k in usage):
        raise Unavailable("unexpected model")
    if not isinstance(response.get("result"), str):
        raise Unavailable("missing CLI result")
    return json.loads(response["result"])
