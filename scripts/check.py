#!/usr/bin/env python3
"""Checks apps against the rules of the catalogue: python3 scripts/check.py [app …]   (all of them without a name)

The rules are in CONTRIBUTING.md. Nothing is started and nothing is downloaded.
"""
import json, re, struct, sys

import jsonschema, yaml

from common import APPS, GIVEN, ROOT, compose_of, placeholders, settings_of, slugs, variables

# A key that would open the server, or that needs something which is not in the folder.
REFUSED = {
    "build": "the catalogue takes finished images only",
    "privileged": "it would open the server",
    "devices": "it would open the server",
    "gpus": "Oxarium has no GPUs yet",
    "network_mode": "it would leave the app's own network",
    "pid": "it would open the server",
    "ipc": "it would open the server",
    "userns_mode": "it would open the server",
    "cgroup": "it would open the server",
    "cgroup_parent": "it would open the server",
    "runtime": "Oxarium chooses it",
    "sysctls": "it would change the server",
    "volumes_from": "name the volume in both services",
    "env_file": "the file is not there; write the variables under `environment`",
    "extends": "write the service out",
    "container_name": "two copies of the app could not run on one machine",
    "ports": "write the port into `web` of oxarium.json; no port of the server is opened",
}
# The dashboard shows an app under its folder's name, beside these pages of its own.
RESERVED = {"compose", "database"}
# The first version that can add something to a project, and so the first that knows an entry without a page.
ADDS = (0, 2, 0)
# What every container may do anyway.
CAPABILITIES = {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "SETFCAP", "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
ACTIVE_SVG = re.compile(r"<\s*(script|foreignObject|iframe|image|use)\b|\son[a-z]+\s*=|javascript:|(?:href|src)\s*=\s*[\"'](?!#)|@import|url\(\s*[\"']?(?!#)", re.I)
SCHEMA = jsonschema.Draft202012Validator(json.loads((ROOT / "schema" / "oxarium.schema.json").read_text(encoding="utf-8")))


def image_problem(image):
    if not isinstance(image, str) or not image:
        return "`image` is missing"
    if "$" in image:
        return "`image` must not come from a variable"
    name, _, digest = image.partition("@")
    tag = name.rsplit("/", 1)[-1].partition(":")[2]
    if digest:
        return None if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) else "the digest of `image` is not a sha256"
    if not re.search(r"\d", tag) or tag in ("latest", "stable", "main"):
        return f"`image: {image}` needs a fixed version, such as `:1.4.2`"
    return None


def volume_problem(volume, named):
    if isinstance(volume, dict):
        kind, source = volume.get("type", "volume"), str(volume.get("source", ""))
        if kind == "tmpfs":
            return None
        if kind != "volume":
            return f"a volume of type `{kind}`: only named volumes"
    else:
        parts = str(volume).split(":")
        source = parts[0] if len(parts) > 1 else ""
    if source.startswith(("/", ".", "~", "$")):
        return f"`{source}` is a path of the server: only named volumes. A small file can stand under `configs` with `content`"
    if source and source not in named:
        return f"the volume `{source}` is not listed under `volumes`"
    return None


def service_problems(name, service, named):
    if not isinstance(service, dict):
        yield "is not a service"
        return
    if problem := image_problem(service.get("image")):
        yield problem
    for key in service:
        if key in REFUSED and service[key] not in (None, False, [], {}):
            yield f"`{key}`: {REFUSED[key]}"
    for volume in service.get("volumes") or []:
        if problem := volume_problem(volume, named):
            yield problem
    extra = {str(c).removeprefix("CAP_") for c in service.get("cap_add") or []} - CAPABILITIES
    if extra:
        yield f"`cap_add`: {', '.join(sorted(extra))} would open the server"
    for option in service.get("security_opt") or []:
        if not str(option).startswith("no-new-privileges"):
            yield f"`security_opt: {option}` would open the server"
    for key in sorted(names_of(service.get("environment"))):
        if key.endswith("_RANDOM_ROOT_PASSWORD"):
            root = key.replace("RANDOM_", "")
            instead = f"`{root}` with a name from `values`, and `{root.replace('PASSWORD', 'HOST')}: localhost`"
            yield f"`{key}`: the image writes that password into its log. Use {instead}"


def names_of(environment):
    return set(environment) if isinstance(environment, dict) else {str(e).split("=")[0] for e in environment or []}


def sources_of(service):
    """The named volumes that a service mounts."""
    for volume in service.get("volumes") or []:
        source = volume.get("source", "") if isinstance(volume, dict) else str(volume).split(":")[0] if ":" in str(volume) else ""
        if source:
            yield source


def managed_problem(name, services):
    service = services[name]
    image = str(service.get("image", "")).split("@")[0]
    # The part before the first slash is a registry when it looks like a host. `supabase/postgres` is another image.
    host, _, rest = image.partition("/")
    path = rest if rest and (any(c in host for c in ".:") or host == "localhost") else image
    if path.split(":")[0] not in ("postgres", "library/postgres", "pgvector/pgvector"):
        return f"is `{image}`; only the images `postgres` and `pgvector/pgvector` can be managed"
    for key in ("command", "entrypoint", "configs"):
        if service.get(key):
            return f"has `{key}`; a managed Postgres cannot follow it"
    names = names_of(service.get("environment"))
    for key in sorted(names):
        if key in ("POSTGRES_INITDB_ARGS", "POSTGRES_HOST_AUTH_METHOD") or (key.startswith("POSTGRES_") and key.endswith("_FILE")):
            return f"has `{key}`; a managed Postgres cannot follow it"
    if "POSTGRES_PASSWORD" not in names:
        return "has no `POSTGRES_PASSWORD`; a managed Postgres always asks for one"
    for other in services:
        if other != name and set(sources_of(service)) & set(sources_of(services[other])):
            return f"shares its data volume with `{other}`; a managed Postgres has none"
    return None


def gives_problems(settings, services, used):
    for name, text in settings.get("gives", {}).items():
        for m in GIVEN.finditer(text):
            if m.group(2) and m.group(2) not in services:
                yield f"gives: `{name}` names the service `{m.group(2)}`, and there is none"
            if m.group(3) and m.group(3) not in used:
                yield f"gives: `{name}` has `${{{m.group(3)}}}`, which docker-compose.yml never uses"
        if "$" in GIVEN.sub("", text):
            yield f"gives: `{name}` has a `$` that is none of `${{NAME}}`, `${{name}}` and `${{name.service}}`"
    if "web" in settings:
        return
    if tuple(map(int, settings["oxarium"].split("."))) < ADDS:
        yield f"oxarium: something without a web page needs at least `{'.'.join(map(str, ADDS))}`"
    first = next(iter(services))
    if not services[first].get("healthcheck"):
        yield f"without a web page the service `{first}` needs a `healthcheck` in docker-compose.yml: it says when others can use it"


def logo_problems(folder):
    logos = [folder / n for n in ("logo.svg", "logo.png") if (folder / n).exists()]
    if len(logos) != 1:
        yield "needs one logo: logo.svg or logo.png"
        return
    data = logos[0].read_bytes()
    if len(data) > 64 * 1024:
        yield f"{logos[0].name} is larger than 64 KiB"
    if logos[0].suffix == ".svg":
        text = data.decode("utf-8", "replace")
        if "<svg" not in text[:2000]:
            yield "logo.svg is not an SVG"
        if found := ACTIVE_SVG.search(text):
            yield f"logo.svg may only draw: `{found.group(0).strip()}` has to go"
        if re.search(r"var\(\s*--[\w-]+\s*\)", text):
            yield "logo.svg takes a colour from a style sheet that is not in the folder"
    elif data[:8] != b"\x89PNG\r\n\x1a\n":
        yield "logo.png is not a PNG"
    else:
        width, height = struct.unpack(">II", data[16:24])
        if width != height or not 64 <= width <= 512:
            yield f"logo.png is {width} × {height}: it has to be a square of 64 to 512"


def problems(slug):
    folder = APPS / slug
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", slug):
        yield "the folder's name may have small letters, digits and `-`"
    if slug in RESERVED:
        yield "Oxarium has a page of its own under this name; take another one for the folder"
    files = {p.name for p in folder.iterdir()}
    for missing in {"docker-compose.yml", "oxarium.json"} - files:
        yield f"{missing} is missing"
    for extra in files - {"docker-compose.yml", "oxarium.json", "logo.svg", "logo.png"}:
        yield f"{extra}: only docker-compose.yml, oxarium.json and the logo belong here"
    yield from logo_problems(folder)
    if not {"docker-compose.yml", "oxarium.json"} <= files:
        return

    try:
        settings = settings_of(slug)
    except ValueError as e:
        yield f"oxarium.json: {e}"
        return
    wrong = sorted(SCHEMA.iter_errors(settings), key=lambda e: list(map(str, e.absolute_path)))
    for e in wrong:
        yield f"oxarium.json: {'.'.join(map(str, e.absolute_path)) or 'the file'}: {e.message[:200]}"
    try:
        text, compose = compose_of(slug)
    except yaml.YAMLError as e:
        yield f"docker-compose.yml: {e}"
        return
    if wrong or not isinstance(compose, dict) or not isinstance(compose.get("services"), dict):
        if not wrong:
            yield "docker-compose.yml has no `services`"
        return
    if len(text) > 64 * 1024:
        yield "docker-compose.yml is larger than 64 KiB"

    services, named = compose["services"], compose.get("volumes") or {}
    for key in ("include", "secrets"):
        if compose.get(key):
            yield f"docker-compose.yml: `{key}` cannot be used in the catalogue"
    for name, volume in named.items():
        if volume and set(volume) - {"name", "labels"}:
            yield f"volume {name}: only a plain volume, without a driver"
    for name, config in (compose.get("configs") or {}).items():
        if not isinstance(config, dict) or "content" not in config:
            yield f"config {name}: write its text under `content`"
    for name, service in services.items():
        for problem in service_problems(name, service, named):
            yield f"{name}: {problem}"

    managed = settings.get("managed", {})
    for entry in settings.get("web", []):
        if entry["service"] not in services:
            yield f"oxarium.json: web: there is no service `{entry['service']}`"
        elif entry["service"] in managed:
            yield f"oxarium.json: `{entry['service']}` cannot be under `web` and under `managed`"
    for name in managed:
        if name not in services:
            yield f"oxarium.json: managed: there is no service `{name}`"
        elif problem := managed_problem(name, services):
            yield f"oxarium.json: managed: `{name}` {problem}"

    used, values, login = placeholders(compose), settings.get("values", {}), settings.get("login", {})
    for problem in gives_problems(settings, services, used):
        yield f"oxarium.json: {problem}"
    for name, usual in sorted(used.items()):
        how = values.get(name)
        if how is None and usual is None:
            yield f"`${{{name}}}` has no value: describe it under `values` in oxarium.json, or give it a default with `${{{name}:-…}}`"
        elif how is None:
            yield f"`${{{name}}}` can be changed at the install: say what it is with `\"{name}\": {{ \"ask\": \"…\" }}` under `values` in oxarium.json"
        elif "ask" in how:
            if usual is not None and "default" in how:
                yield f"oxarium.json: values: `{name}` has its default in docker-compose.yml already"
            usual = how.get("default", usual)
            if "choices" in how and usual and usual not in how["choices"]:
                yield f"oxarium.json: values: `{name}` is `{usual}` unless somebody changes it, and that is not one of the choices"
        if usual and login.get("user") == usual:
            yield f"oxarium.json: login.user: write `${{{name}}}`, so that it is right when somebody chose another"
    for name in sorted(set(values) - set(used)):
        yield f"oxarium.json: values: docker-compose.yml never uses `{name}`"
    for field in ("user", "password"):
        for name, _ in variables(login.get(field, "")):
            if name not in used:
                yield f"oxarium.json: login.{field}: docker-compose.yml never uses `{name}`"
    for language, texts in settings.get("translations", {}).items():
        if "note" in texts and "note" not in login:
            yield f"oxarium.json: translations.{language}.note: `login` has no note"
        for name in sorted(set(texts.get("ask", {})) - {n for n, how in values.items() if "ask" in how}):
            yield f"oxarium.json: translations.{language}.ask: `{name}` is not asked under `values`"


def main():
    failed = 0
    names = slugs(sys.argv[1:])
    for slug in names:
        found = list(problems(slug))
        failed += bool(found)
        print(f"{'✗' if found else '✓'} {slug}")
        for problem in found:
            print(f"    {problem}")
    print(f"{len(names) - failed} of {len(names)} apps follow the rules")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
