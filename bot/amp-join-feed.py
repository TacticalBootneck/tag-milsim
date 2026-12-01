"""Export only effective game join passwords from the two local AMP instances."""
import grp
import json
import os
import pathlib
import sys
import tempfile
import time

BASE = pathlib.Path("/home/amp/.ampdata/instances")
FEED = pathlib.Path("/run/tag-amp-join/servers.json")
INSTANCES = {"s1": "TAGTraining01", "s2": "TAGOperations01"}
TICKS = os.sysconf("SC_CLK_TCK")


def active_servers():
    configs = {
        (BASE / name / "arma-reforger/1874900/Configs/serverconfig.json").resolve(): key
        for key, name in INSTANCES.items()
    }
    matches = {}
    for proc in pathlib.Path("/proc").glob("[0-9]*"):
        try:
            exe = pathlib.Path(os.readlink(proc / "exe")).name.lower()
            if not exe.startswith("armareforgerserver"):
                continue
            args = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
            cwd = pathlib.Path(os.readlink(proc / "cwd"))
            for i, arg in enumerate(args):
                if arg == "-config" and i + 1 < len(args):
                    path = args[i + 1]
                elif arg.startswith("-config="):
                    path = arg.partition("=")[2]
                else:
                    continue
                config = (cwd / path).resolve()
                if config in configs:
                    start = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[19])
                    matches.setdefault(configs[config], []).append((proc.name, start, config))
                break
        except (OSError, ValueError, IndexError):
            continue
    return matches


def read_applied(config, start, previous, identity):
    if previous.get("process") == identity and isinstance(previous.get("password"), str):
        return previous["password"]
    # An edit after launch is a pending password. Wait until an instance has
    # started with that file instead of publishing the pending value.
    boot_ns = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    start_ns = boot_ns + start * 1_000_000_000 // TICKS
    with config.open() as file:
        before = os.fstat(file.fileno())
        if before.st_mtime_ns > start_ns:
            return None
        data = json.load(file)
        after = config.stat()
        if (before.st_ino, before.st_mtime_ns) != (after.st_ino, after.st_mtime_ns):
            return None
    join = data["game"]["password"]
    return join if isinstance(join, str) and len(join) <= 128 and not any(ord(c) < 32 for c in join) else None


def main():
    try:
        previous = json.loads(FEED.read_text()).get("servers", {})
    except (OSError, ValueError):
        previous = {}
    servers = {}
    status = {}
    matches = active_servers()
    for key in INSTANCES:
        processes = matches.get(key, [])
        status[key] = 'no matching running Reforger process' if not processes else 'multiple matching Reforger processes'
        if len(processes) != 1:
            continue
        pid, start, config = processes[0]
        identity = f"{pid}:{start}"
        try:
            password = read_applied(config, start, previous.get(key, {}), identity)
            if password is not None:
                servers[key] = {"process": identity, "password": password}
                status[key] = 'join details ready'
            else:
                status[key] = 'saved config is newer than the running process, or the join password is invalid'
        except (OSError, ValueError, KeyError, TypeError):
            status[key] = 'could not read the game config'
    with tempfile.NamedTemporaryFile(dir=FEED.parent, delete=False, mode="w") as file:
        path = pathlib.Path(file.name)
        try:
            json.dump({"updatedAt": int(time.time() * 1000), "servers": servers, "status": status}, file)
            file.flush()
            os.fchown(file.fileno(), -1, grp.getgrnam('ubuntu').gr_gid)
            os.fchmod(file.fileno(), 0o640)
            path.replace(FEED)
        finally:
            path.unlink(missing_ok=True)


def show_status():
    try:
        feed = json.loads(FEED.read_text())
        if abs(int(time.time() * 1000) - feed["updatedAt"]) >= 90_000:
            print("TAG AMP join feed is stale.")
            return
        for key in INSTANCES:
            print(f"{key.upper()}: {feed.get('status', {}).get(key, 'state unavailable')}")
    except (OSError, ValueError, KeyError, TypeError):
        print("TAG bot account could not read the local join feed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--status"]:
        show_status()
    else:
        main()
