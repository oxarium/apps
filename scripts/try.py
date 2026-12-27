#!/usr/bin/env python3
"""Starts one app with plain Docker Compose and opens its page: python3 scripts/try.py <app> [--keep]

Every ${NAME} gets a value the way an install fills it. The app is started, its pages have to answer, it is replaced by new
containers on the same volumes, and its pages have to answer again. What it gives to a project has to answer too, to another
container beside it. No password that was made for it may stand in a log. Then every container has to stay up for a while, and the app
may not take clearly more memory than its oxarium.json says: each container sees as much of it as a small server has. What it wrote
outside its volumes is listed: that is gone with every new container. At the end it is removed with its volumes, unless --keep.
"""
import argparse, collections, html, json, os, pathlib, re, subprocess, sys, tempfile, time, urllib.error, urllib.request

from common import APPS, compose_of, fill, given, placeholders, settings_of, slugs

PATIENCE_S = 300
WATCHED_S = 30  # after its pages answer
MEMORY_MARGIN = 1.1  # a start is never twice the same
NEIGHBOUR = "busybox:1.37"
SMALL_SERVER = "4g"  # Java and others take a part of the memory that they see, however much that is
# What a program may lose with its container.
FLEETING = re.compile(r"^/(tmp|run|var/(run|tmp|cache|log|lock)|dev|proc|sys|etc/(hosts|hostname|resolv\.conf|mtab))(/|$)|/(\.cache|\.npm|__pycache__)(/|$)")


def run(*command, **kw):
    return subprocess.run(command, text=True, **kw)


def asks(url):
    """The status of the page after redirects and its title, or None while nothing answers."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "oxarium-apps"}), timeout=10) as answer:
            return answer.status, title_of(answer.read(200_000))
    except urllib.error.HTTPError as e:
        return e.code, title_of(e.read(200_000))
    except (OSError, ValueError):
        return None, ""


def title_of(page):
    """What the page calls itself, so that somebody who reads the log sees that it is the app and not an empty web server."""
    found = re.search(r"<title[^>]*>(.*?)</title>", page.decode(errors="replace"), re.S | re.I)
    return " ".join(html.unescape(found.group(1)).split())[:80] if found else "no title"


def wait_for(pages, compose):
    """Seconds until every page answers. A page that wants a password is a page that answers."""
    start, waiting, last = time.monotonic(), dict(pages), {}
    while waiting:
        for service, url in list(waiting.items()):
            last[service], title = asks(url)
            if last[service] is not None and (last[service] < 400 or last[service] in (401, 403)):
                print(f"  {service}: {last[service]} after {time.monotonic() - start:.0f} s, {title!r}")
                del waiting[service]
        if waiting and time.monotonic() - start > PATIENCE_S:
            print(f"  no answer within {PATIENCE_S} s: " + ", ".join(f"{s} ({last[s] or 'nothing listens'})" for s in waiting))
            run(*compose, "ps", "--all")
            run(*compose, "logs", "--no-color", "--tail", "80")
            sys.exit(1)
        time.sleep(1)


def beside(project, gives):
    """Every address in what it gives has a service behind it that answers to a container next to it."""
    for name, text in gives.items():
        found = re.match(r"([a-z0-9+]+)://(?:[^@/]*@)?([^:/@]+):(\d+)", text)
        if not found:
            continue
        host, port = found.group(2), found.group(3)
        if run("docker", "run", "--rm", "--quiet", "--network", f"{project}_default", NEIGHBOUR, "nc", "-z", "-w", "5", host, port).returncode:
            sys.exit(f"  {name}: nothing answers at {host}:{port}")
        print(f"  {name}: {found.group(1)} answers at {host}:{port}")


def secrets_of(settings, values):
    """What was made for this install and is for nobody else to read."""
    hidden = lambda how: how.get("generate") in ("password", "hex", "base64") or how.get("type") == "secret"
    return {name: values[name] for name, how in settings.get("values", {}).items() if name in values and hidden(how)}


def told(compose, hidden):
    """The passwords that stand in a log: whoever may read the logs could sign in with them."""
    for service in run(*compose, "ps", "--all", "--services", stdout=subprocess.PIPE).stdout.split():
        kept = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "errors": "replace"}
        log = run(*compose, "logs", "--no-color", "--no-log-prefix", service, **kept).stdout
        yield from (f"the log of `{service}` shows the value of `{name}`" for name, value in hidden.items() if value in log)


def containers(compose):
    """Name → restarts, status, exit code and health of every container of the app."""
    ids = run(*compose, "ps", "--all", "--quiet", stdout=subprocess.PIPE).stdout.split()
    form = "{{.Name}} {{.RestartCount}} {{.State.Status}} {{.State.ExitCode}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}}"
    lines = run("docker", "inspect", "--format", form, *ids, stdout=subprocess.PIPE).stdout.splitlines()
    return {name.lstrip("/"): (int(restarts), status, int(code), health) for name, restarts, status, code, health in map(str.split, lines)}


def fallen(compose):
    """The containers that do not stay up while nobody does anything. The page may answer all the same: another one has it.

    Some end themselves once, right after they have written their settings (Hoppscotch). Those get a second, longer look."""
    def fell(name):
        return now[name][0] > before.get(name, now[name])[0]

    before = containers(compose)
    time.sleep(WATCHED_S)
    now = containers(compose)
    if any(fell(name) and status == "running" for name, (_, status, _, _) in now.items()):
        before = now
        time.sleep(2 * WATCHED_S)
        now = containers(compose)
    for name, (restarts, status, code, health) in now.items():
        if fell(name) or status == "restarting":
            problem = f"`{name}` does not stay up ({restarts} restarts)"
        elif status == "exited" and code:
            problem = f"`{name}` ended with {code}"
        elif health == "unhealthy":
            problem = f"`{name}` is unhealthy by its own check"
        else:
            if restarts:
                print(f"  {name}: {restarts} restarts until it stayed up")
            continue
        run("docker", "logs", "--tail", "60", name)
        yield problem


def outside(compose):
    """Prints where a container wrote outside its volumes, so that whoever adds the app looks at it once."""
    for name in containers(compose):
        changes = run("docker", "diff", name, stdout=subprocess.PIPE, errors="replace").stdout.splitlines()
        paths = [c[2:] for c in changes if c[:1] in "AC"]
        # A folder stands there beside what changed in it.
        folders = {p.rpartition("/")[0] for p in paths}
        places = collections.defaultdict(list)
        for p in paths:
            if p not in folders and not FLEETING.search(p):
                places["/".join(p.split("/")[:-1][:4]) or "/"].append(p)
        for place, files in sorted(places.items(), key=lambda x: -len(x[1]))[:12]:
            print(f"  {name} wrote outside its volumes: {place}: {len(files)}, such as {files[0]}")


def memory(compose, managed):
    """MiB of the app's containers now, without the services that Oxarium provides."""
    ids = run(*compose, "ps", "-q", stdout=subprocess.PIPE).stdout.split()
    if not ids:
        return 0
    lines = run("docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", *ids, stdout=subprocess.PIPE).stdout.splitlines()
    total, units = 0.0, {"GiB": 1024, "MiB": 1, "KiB": 1 / 1024, "B": 1 / 1024 / 1024}
    for line in lines:
        name, used = line.split()[:2]
        unit = next(u for u in units if used.endswith(u))
        mib = float(used[: -len(unit)]) * units[unit]
        ours = any(f"-{m}-" in name for m in managed)
        print(f"  {name}: {mib:.0f} MiB{' (managed, not counted)' if ours else ''}")
        total += 0 if ours else mib
    return total


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("app")
    options.add_argument("--keep", action="store_true", help="leave it running")
    options.add_argument("--port", type=int, default=18080, help="the first port of this machine to use")
    options = options.parse_args()
    slug = slugs([options.app])[0]
    settings, (_, compose_file) = settings_of(slug), compose_of(slug)

    pages, override, addresses = {}, {"services": {}}, {}
    for i, entry in enumerate(settings.get("web", [])):
        port, service = options.port + i, entry["service"]
        base = f"http://localhost:{port}"
        pages[service] = base + entry.get("path", "/")
        override["services"].setdefault(service, {"ports": []})["ports"].append(f"127.0.0.1:{port}:{entry['port']}")
        for name in [f".{service}"] + ([""] if i == 0 else []):
            addresses["url" + name], addresses["host" + name] = base, f"localhost:{port}"
    for service in compose_file["services"]:
        override["services"].setdefault(service, {})["mem_limit"] = SMALL_SERVER

    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        (folder / "override.json").write_text(json.dumps(override))
        usual = placeholders(compose_file)
        values = fill(settings, addresses, usual)
        gives = given(settings, compose_file["services"], {**usual, **values})
        environment = {**os.environ, **values}
        compose = ["docker", "compose", "-p", f"try-{slug}", "-f", str(APPS / slug / "docker-compose.yml"), "-f", str(folder / "override.json")]
        os.environ.update(environment)
        hidden, problems, ok = secrets_of(settings, values), [], False
        try:
            for wait in (10, 40, 0):  # a registry stumbles at times
                if not run(*compose, "pull", "--quiet").returncode:
                    break
                if not wait:
                    sys.exit(f"{slug}: its images could not be loaded")
                time.sleep(wait)
            # Without a page its `healthcheck` says that it is there.
            up = ["up", "-d"] + ([] if pages else ["--wait", "--wait-timeout", str(PATIENCE_S)])
            for step, command in (("start", up), ("again, with new containers on the same volumes", [*up, "--force-recreate"])):
                print(f"{slug}: {step}", flush=True)
                start = time.monotonic()
                if run(*compose, *command).returncode:
                    run(*compose, "logs", "--no-color", "--tail", "80")
                    sys.exit(1)
                if pages:
                    wait_for(pages, compose)
                else:
                    print(f"  healthy after {time.monotonic() - start:.0f} s")
                beside(f"try-{slug}", gives)
                problems += told(compose, hidden)
            problems += fallen(compose)
            problems += told(compose, hidden)
            outside(compose)
            used = memory(compose, settings.get("managed", {}))
            print(f"  together {used:.0f} MiB, oxarium.json says {settings['memory']}")
            if used > settings["memory"] * MEMORY_MARGIN:
                problems.append(f"it takes {used:.0f} MiB right after its start; write at least that as `memory`")
            if problems:
                sys.exit(f"{slug}: " + "; ".join(dict.fromkeys(problems)))
            ok = True
        finally:
            if options.keep and ok:
                print("it stays: " + ", ".join([*pages.values(), *gives.values()]) + f"\nremove it with: docker compose -p try-{slug} down -v")
            else:
                run(*compose, "down", "-v", "--timeout", "5", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
