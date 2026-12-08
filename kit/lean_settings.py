#!/usr/bin/env python3
"""Lean worker settings writer, shared by runner.sh and runner.ps1 (docs/lean-workers.md § Launch recipe).

usage: lean_settings.py <settings out> <repo root> <hook command or ''> <LOOPSTER_WORKER_CLAUDEAI> <LOOPSTER_WORKER_HOOKS>
                        <LOOPSTER_WORKER_PLUGINS_DROP> <plugin list file or ''> <MCP config out> <LOOPSTER_WORKER_MCP> [<hook shell>]
                        [<guard hook command or ''>]

Writes the lean worker's settings file and, with LOOPSTER_WORKER_CLAUDEAI=0, the strict MCP config holding only
the LOOPSTER_WORKER_MCP servers; prints one message per line for the runner's lean_log_once. <hook shell>
(runner.ps1: powershell) adds "shell" to the kit's hook entries; empty or absent = no "shell" key. The hooks are a
list: the turn-budget hook (<hook command>, on PostToolUse) and the repeat guard (<guard hook command>, kit 4.7,
FEATURES § 18.2: on PostToolUse and PostToolUseFailure); an empty or absent one is not registered.
"""
import json, os, sys
out, repo, hook, claudeai, hooks, drop, plist, mcpout, keep = sys.argv[1:10]
hook_shell = sys.argv[10] if len(sys.argv) > 10 else ""
guard_hook = sys.argv[11] if len(sys.argv) > 11 else ""
HOOKS = [(c, ev) for c, ev in ((hook, ("PostToolUse",)), (guard_hook, ("PostToolUse", "PostToolUseFailure"))) if c]
os.umask(0o077)  # both files copy user config (env, MCP headers): may hold tokens
def write_private(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
        f.write("\n")
    os.chmod(p, 0o600)
def load(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, (dict, list)) else {}
    except Exception:
        return {}
def merge(a, b):  # later scope wins; nested objects merge; lists are joined without duplicates
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            merge(a[k], v)
        elif isinstance(v, list) and isinstance(a.get(k), list):
            a[k] = a[k] + [x for x in v if x not in a[k]]
        else:
            a[k] = json.loads(json.dumps(v))
    return a
merged = {}
cfg_dir = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")  # as Claude Code resolves it
for src in (os.path.join(cfg_dir, "settings.json"), os.path.join(repo, ".claude", "settings.json"),
            os.path.join(repo, ".claude", "settings.local.json")):
    d = load(src)
    if isinstance(d, dict):
        merge(merged, d)
s = {}
if hooks == "0":  # --setting-sources "": the platform's settings come back here, without hooks
    s = {k: v for k, v in merged.items() if k not in ("hooks", "statusLine")}
    if not HOOKS:
        s["disableAllHooks"] = True
for cmd, events in HOOKS:
    entry = {"type": "command", "command": cmd}
    if hook_shell:
        entry["shell"] = hook_shell
    for ev in events:
        s.setdefault("hooks", {}).setdefault(ev, [{"matcher": "*", "hooks": []}])[0]["hooks"].append(entry)
if claudeai == "0":
    s["disableClaudeAiConnectors"] = True
    s["syncClaudeAiSkills"] = False
names = drop.split()
if names:
    enabled = [k for k, v in (merged.get("enabledPlugins") or {}).items() if v]
    listed = load(plist) if plist else []
    if isinstance(listed, list):
        enabled += [p["id"] for p in listed if isinstance(p, dict) and p.get("enabled") and isinstance(p.get("id"), str)]
    ep = dict(s.get("enabledPlugins") or {})
    for n in names:
        hits = sorted({i for i in enabled if i.split("@")[0] == n})
        if not hits:
            print("lean worker: plugin %s not enabled; ignored" % n)
        for i in hits:
            ep[i] = False
    if ep:
        s["enabledPlugins"] = ep
# MCP servers: user (~/.claude.json mcpServers) < project (.mcp.json) < local (~/.claude.json projects entry);
# with CLAUDE_CONFIG_DIR set, Claude Code keeps .claude.json inside that folder
servers, mcpjson = {}, set()
cj = load(os.path.join(os.path.expanduser(os.environ["CLAUDE_CONFIG_DIR"]), ".claude.json")
          if os.environ.get("CLAUDE_CONFIG_DIR") else os.path.expanduser("~/.claude.json"))
cj = cj if isinstance(cj, dict) else {}
mj = load(os.path.join(repo, ".mcp.json"))
scopes = [(cj.get("mcpServers"), False), (mj.get("mcpServers") if isinstance(mj, dict) else None, True)]
projects = cj.get("projects") if isinstance(cj.get("projects"), dict) else {}
for key in dict.fromkeys((repo, os.path.realpath(repo))):
    entry = projects.get(key)
    if isinstance(entry, dict):
        scopes.append((entry.get("mcpServers"), False))
for d, is_mcpjson in scopes:
    if isinstance(d, dict):
        for name, conf in d.items():
            servers[name] = conf
            if is_mcpjson:
                mcpjson.add(name)
            else:
                mcpjson.discard(name)
kept = []
for n in keep.split():
    if n not in servers:
        print("lean worker: MCP server %s not configured; ignored" % n)
    elif n not in kept:
        kept.append(n)
if claudeai == "0":  # strict: only the kept servers (it drops the claude.ai connectors too)
    write_private(mcpout, {"mcpServers": {n: servers[n] for n in kept}})
else:
    denied = [{"serverName": n} for n in servers if n not in kept]
    if denied:
        s["deniedMcpServers"] = list(s.get("deniedMcpServers") or []) + [x for x in denied if x not in (s.get("deniedMcpServers") or [])]
    on = [n for n in kept if n in mcpjson]
    if on:
        s["enabledMcpjsonServers"] = list(s.get("enabledMcpjsonServers") or []) + [n for n in on if n not in (s.get("enabledMcpjsonServers") or [])]
write_private(out, s)
