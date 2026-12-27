"""What the scripts share: reading an app's folder and filling the ${NAME}s of its compose file."""
import base64, json, pathlib, re, secrets, string, sys, uuid

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
APPS = ROOT / "apps"
# $$ | ${NAME}, ${NAME:-default}, ${NAME-default}, ${NAME:?text} … | $NAME
VARIABLE = re.compile(r"\$(?:(\$)|\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+])([^}]*))?\}|([A-Za-z_][A-Za-z0-9_]*))")


class UniqueKeys(yaml.SafeLoader):
    """YAML lets the second of two equal keys win. Nobody means that."""


def _mapping(loader, node, deep=False):
    seen = set()
    for key, _ in node.value:
        name = loader.construct_object(key, deep=True)
        if name != "<<" and name in seen:
            raise yaml.constructor.ConstructorError(None, None, f"`{name}` stands there twice", key.start_mark)
        seen.add(name)
    loader.flatten_mapping(node)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=True)


UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def slugs(wanted):
    known = sorted(p.name for p in APPS.iterdir() if p.is_dir())
    unknown = [w for w in wanted if w not in known]
    if unknown:
        sys.exit(f"no such app: {', '.join(unknown)}")
    return wanted or known


def compose_of(slug):
    text = (APPS / slug / "docker-compose.yml").read_text(encoding="utf-8")
    return text, yaml.load(text, Loader=UniqueKeys)


def settings_of(slug):
    return json.loads((APPS / slug / "oxarium.json").read_text(encoding="utf-8"))


def variables(value):
    """Every ${NAME} in the compose file's values, with its default (None: it has none)."""
    if isinstance(value, dict):
        for v in value.values():
            yield from variables(v)
    elif isinstance(value, list):
        for v in value:
            yield from variables(v)
    elif isinstance(value, str):
        for m in VARIABLE.finditer(value):
            if not m.group(1):
                yield m.group(2) or m.group(5), m.group(4) if (m.group(3) or "").endswith("-") else None


def placeholders(compose):
    """The names a compose file asks for: its default, or None when one place has none."""
    out = {}
    for name, usual in variables([compose.get("services"), compose.get("configs")]):
        out[name] = usual if name not in out or usual is None else out[name]
    return out


# ${name} | ${name.service} | ${NAME}
GIVEN = re.compile(r"\$\{(?:(name)(?:\.([A-Za-z0-9._-]+))?|([A-Za-z_][A-Za-z0-9_]*))\}")


def given(settings, services, values):
    """What a project gets from `gives`. Beside plain Docker Compose the services keep the names of their file."""
    first = next(iter(services))
    return {name: GIVEN.sub(lambda m: m.group(2) or first if m.group(1) else values[m.group(3)], text) for name, text in settings.get("gives", {}).items()}


def generate(kind, length=None):
    letters = string.ascii_letters + string.digits
    if kind == "password":
        return "".join(secrets.choice(letters) for _ in range(length or 32))
    if kind == "hex":
        return secrets.token_hex(64)[: length or 64]
    if kind == "base64":
        return base64.b64encode(secrets.token_bytes(32)).decode()
    if kind == "uuid":
        return str(uuid.uuid4())
    return "user" + secrets.token_hex(3)


SAMPLES = {"email": "someone@example.com", "url": "https://example.com", "number": "1", "secret": "a-long-secret", "text": "text"}


def fill(settings, addresses, usual):
    """A value for every name under `values`, as an install would choose them. What has a default in the compose file keeps it."""
    out = {}
    for name, how in settings.get("values", {}).items():
        if "generate" in how:
            out[name] = generate(how["generate"], how.get("length"))
        elif "value" in how:
            out[name] = re.sub(r"\$\{((?:url|host)(?:\.[^}]+)?)\}", lambda m: addresses[m.group(1)], how["value"])
        elif "default" in how:
            out[name] = how["default"]
        elif not how.get("optional") and usual.get(name) is None:
            out[name] = how["choices"][0] if how.get("type") == "choice" else SAMPLES[how.get("type", "text")]
    return out
