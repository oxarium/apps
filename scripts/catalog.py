#!/usr/bin/env python3
"""Builds dist/catalog.tar.gz: catalog.json and the logos. What an Oxarium server reads.

    { "format": 1, "generated_at": "…", "apps": [ {
        "slug": "umami", "revision": "3f0c…", "updated_at": "…",
        "settings": { … oxarium.json … }, "compose": "…", "logo": "logos/umami.svg",
        "images": { "postgres:18.7-alpine": { "digest": "sha256:…", "bytes": 108003149 } } } ] }

`digest` is the image for linux/amd64 at this moment, and `bytes` what a server downloads for it. `revision` changes when an install
would become something else, so that nobody is offered an update for a corrected sentence or a new logo. A server passes over what
it does not know in here: a new field needs no new `format`.
"""
import concurrent.futures, datetime, gzip, hashlib, io, json, random, re, subprocess, sys, tarfile, time
import urllib.error, urllib.parse, urllib.request

from common import APPS, ROOT, compose_of, settings_of, slugs

INDEX = ("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFEST = ("application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json")
DOCKER_HUB, ITS_MIRROR = "registry-1.docker.io", "mirror.gcr.io"
WAITS = (2, 8, 25)  # seconds before a registry is asked again


def fetch(url, headers):
    """A registry that has had enough questions, or that stumbles, is asked again after a while."""
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "oxarium-apps", **headers}), timeout=30) as answer:
                return answer.read(4 << 20), answer.headers
        except OSError as e:  # a refusal (HTTPError), no connection, no answer in time
            if wait is None or getattr(e, "code", 503) not in (429, 500, 502, 503, 504):
                raise
        time.sleep(wait * random.uniform(1, 2))


def split(image):
    name, _, digest = image.partition("@")
    first = name.split("/")[0]
    if "/" not in name or not ("." in first or ":" in first or first == "localhost"):
        host, name = DOCKER_HUB, name if "/" in name else "library/" + name
    else:
        host, name = name.split("/", 1)
        host = DOCKER_HUB if host == "docker.io" else host
    path, _, tag = name.partition(":")
    return host, path, digest or tag


def manifest(host, path, reference, token):
    url = f"https://{host}/v2/{path}/manifests/{reference}"
    headers = {"Accept": ", ".join(INDEX + MANIFEST), **({"Authorization": f"Bearer {token}"} if token else {})}
    try:
        body, _ = fetch(url, headers)
        return body, token
    except urllib.error.HTTPError as e:
        challenge = dict(re.findall(r'(\w+)="([^"]*)"', e.headers.get("WWW-Authenticate", "")))
        if e.code != 401 or token or "realm" not in challenge:
            raise
    query = urllib.parse.urlencode({"service": challenge.get("service", host), "scope": f"repository:{path}:pull"})
    answer = json.loads(fetch(f"{challenge['realm']}?{query}", {})[0])
    return manifest(host, path, reference, answer.get("token") or answer["access_token"])


def resolve(image):
    host, path, reference = split(image)
    try:
        return look_up(host, path, reference)
    except urllib.error.HTTPError as e:
        # Docker Hub answers so many questions from one address and then none for hours. Google's copy of it has the same manifests.
        if e.code != 429 or host != DOCKER_HUB:
            raise
        return look_up(ITS_MIRROR, path, reference)


def look_up(host, path, reference):
    body, token = manifest(host, path, reference, None)
    found = json.loads(body)
    if "manifests" in found:
        fits = [m for m in found["manifests"] if (m.get("platform") or {}).get("os") == "linux" and m["platform"].get("architecture") == "amd64"]
        if not fits:
            raise ValueError("there is no image for linux/amd64")
        body, _ = manifest(host, path, fits[0]["digest"], token)
        found = json.loads(body)
    size = sum(layer["size"] for layer in found["layers"]) + found["config"]["size"]
    return {"digest": "sha256:" + hashlib.sha256(body).hexdigest(), "bytes": size}


def git(*command):
    return subprocess.run(["git", "-C", str(ROOT), *command], text=True, stdout=subprocess.PIPE, check=True).stdout.strip()


def revision(compose, settings):
    """What an install does: the compose file, and what oxarium.json adds to it, without the words that people read."""
    values = {name: {k: v for k, v in value.items() if k != "ask"} | {"asked": "ask" in value} for name, value in settings.get("values", {}).items()}
    # What it gives is no part of an app that runs alone.
    shows = settings["web"] if "web" in settings else settings["gives"]
    does = json.dumps([compose, shows, settings.get("managed", {}), values], sort_keys=True)
    return hashlib.sha256(does.encode()).hexdigest()[:12]


def main():
    apps, images = [], {}
    names = slugs([])
    for slug in names:
        for service in compose_of(slug)[1]["services"].values():
            images[service["image"]] = None
    wrong = 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        waiting = {pool.submit(resolve, image): image for image in images}
        for done in concurrent.futures.as_completed(waiting):
            try:
                images[waiting[done]] = done.result()
            except Exception as e:  # say it for every image, then stop
                wrong += 1
                print(f"{waiting[done]}: {e}", file=sys.stderr)
    if wrong:
        sys.exit(1)

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as archive:
        def add(name, data):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            archive.addfile(info, io.BytesIO(data))

        logos = []
        for slug in names:
            folder = APPS / slug
            logo = next(p for p in (folder / "logo.svg", folder / "logo.png") if p.exists())
            text, compose = compose_of(slug)
            settings = settings_of(slug)
            settings.pop("$schema", None)
            apps.append({
                "slug": slug,
                "revision": revision(text, settings),
                "updated_at": git("log", "-1", "--format=%cI", "--", f"apps/{slug}"),
                "settings": settings,
                "compose": text,
                "logo": f"logos/{slug}{logo.suffix}",
                "images": {s["image"]: images[s["image"]] for s in compose["services"].values()},
            })
            logos.append((apps[-1]["logo"], logo.read_bytes()))
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        add("catalog.json", json.dumps({"format": 1, "generated_at": now, "apps": apps}, ensure_ascii=False, separators=(",", ":")).encode())
        for name, data in logos:
            add(name, data)

    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    data = gzip.compress(out.getvalue(), 9, mtime=0)
    (dist / "catalog.tar.gz").write_bytes(data)
    (dist / "SHA256SUMS").write_text(f"{hashlib.sha256(data).hexdigest()}  catalog.tar.gz\n")
    print(f"{len(apps)} apps, {len(images)} images, {len(data)} bytes")


if __name__ == "__main__":
    main()
