"""Export only effective game join passwords from the two local AMP instances."""
import ipaddress
import grp
import json
import os
import pathlib
import socket
import sys
import tempfile
import time

BASE = pathlib.Path("/home/amp/.ampdata/instances")
FEED = pathlib.Path("/run/tag-amp-join/servers.json")
CACHE = pathlib.Path("/var/lib/tag-amp-join/last-known.json")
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


def read_password(config):
    with config.open() as file:
        before = os.fstat(file.fileno())
        data = json.load(file)
        after = config.stat()
        if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
            raise ValueError("Config changed while reading")
    join = data["game"]["password"]
    if not isinstance(join, str) or len(join) > 128 or any(ord(c) < 32 for c in join):
        raise ValueError("Invalid join password")
    return join, before.st_mtime_ns


def read_applied(config, start, previous, identity):
    if previous.get("process") == identity and isinstance(previous.get("password"), str):
        return previous["password"]
    # An edit after launch is a pending password. Wait until an instance has
    # started with that file instead of publishing the pending value.
    boot_ns = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    start_ns = boot_ns + start * 1_000_000_000 // TICKS
    password, modified = read_password(config)
    return password if modified <= start_ns else None


def player_count(config):
    query = json.loads(config.read_text()).get("a2s", {})
    port = query.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        return None
    address = ipaddress.IPv4Address(query.get("address") or "0.0.0.0")
    if address.is_unspecified:
        address = ipaddress.IPv4Address("127.0.0.1")
    header = bytes.fromhex("ffffffff")
    request = header + b"TSource Engine Query\0"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(0.75)
        client.connect((str(address), port))
        client.send(request)
        response = client.recv(4096)
        if response.startswith(header + b"A") and len(response) == 9:
            client.send(request + response[5:9])
            response = client.recv(4096)
    if not response.startswith(header + b"I") or len(response) < 8:
        return None
    # Skip the four NUL-terminated strings after the protocol byte, then app ID.
    offset = 6
    for _ in range(4):
        offset = response.find(b"\0", offset) + 1
        if not offset:
            return None
    return response[offset + 2] if len(response) >= offset + 5 else None


def main():
    try:
        previous = json.loads(FEED.read_text()).get("servers", {})
    except (OSError, ValueError):
        previous = {}
    servers = {}
    status = {}
    players = {}
    names = {}
    try:
        configured = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        configured = {}
    matches = active_servers()
    for key in INSTANCES:
        config_path = BASE / INSTANCES[key] / "arma-reforger/1874900/Configs/serverconfig.json"
        try:
            name = json.loads(config_path.read_text())["game"]["name"]
            if isinstance(name, str) and name.strip():
                names[key] = name.strip()[:200]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        processes = matches.get(key, [])
        status[key] = 'no matching running Reforger process' if not processes else 'multiple matching Reforger processes'
        if len(processes) <= 1:
            try:
                password, _ = read_password(BASE / INSTANCES[key] / "arma-reforger/1874900/Configs/serverconfig.json")
                configured[key] = password
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if len(processes) != 1:
            continue
        pid, start, config = processes[0]
        identity = f"{pid}:{start}"
        try:
            count = player_count(config)
            if count is not None:
                players[key] = count
        except (OSError, ValueError, AttributeError):
            pass
        try:
            password = read_applied(config, start, previous.get(key, {}), identity)
            if password is not None:
                servers[key] = {"process": identity, "password": password}
                status[key] = 'join details ready'
            else:
                status[key] = 'saved config is newer than the running process, or the join password is invalid'
        except (OSError, ValueError, KeyError, TypeError):
            status[key] = 'could not read the game config'
    if CACHE.parent.exists():
        with tempfile.NamedTemporaryFile(dir=CACHE.parent, delete=False, mode="w") as saved:
            path = pathlib.Path(saved.name)
            try:
                json.dump(configured, saved)
                saved.flush()
                path.replace(CACHE)
            finally:
                path.unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile(dir=FEED.parent, delete=False, mode="w") as file:
        path = pathlib.Path(file.name)
        try:
            json.dump({"updatedAt": int(time.time() * 1000), "servers": servers, "status": status, "players": players, "names": names, "configured": configured}, file)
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
