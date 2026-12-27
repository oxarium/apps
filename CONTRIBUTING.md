# Adding an app

One folder, three files:

```
apps/your-app/
├─ docker-compose.yml
├─ oxarium.json
└─ logo.svg             or logo.png, a square of 64 to 512 pixels, 64 KiB at most
```

The folder's name is the app's name in small letters, with `-` for spaces. One app per pull request.

## What fits

- An app with a web page, or something that other people's code needs beside it, such as a cache, a queue or a database.
- It runs from finished, public images. The images come from the app's makers or are Docker's official ones, not somebody's own copy.
- It needs nothing but its containers and named volumes. Apps that want the Docker socket, a folder of the server, the host's network or extra
  privileges do not run on Oxarium, so they cannot be listed.

## docker-compose.yml

Take the file that the app's makers publish and change as little as possible. It has to work with plain `docker compose up`.

| | |
| --- | --- |
| Images | A fixed version, `:1.4.2`, never `latest` |
| Data | Named volumes, also listed under `volumes` |
| Ports | None. The port goes into `web` of `oxarium.json` |
| Passwords and keys | `${NAME}`, never a value in the file, and none that the image makes up: that one ends up in its log |
| A small configuration file | Under `configs`, with `content` |
| A service that others wait for | `healthcheck`, and `depends_on` with `condition: service_healthy` |
| Not allowed | `build`, `container_name`, `privileged`, `devices`, `network_mode`, `env_file` and everything else that opens the server or needs a file which is not here |

## oxarium.json

```json
{
  "$schema": "../../schema/oxarium.schema.json",
  "name": "Umami",
  "description": "Website statistics without cookies.",
  "category": "analytics",
  "website": "https://umami.is",
  "memory": 300,
  "web": [{ "service": "umami", "port": 3000 }],
  "managed": { "db": "postgres" },
  "values": {
    "DB_PASSWORD": { "generate": "password" },
    "APP_SECRET": { "generate": "hex" }
  }
}
```

With the `$schema` line your editor completes the fields and marks mistakes.

| Field | |
| --- | --- |
| `name`, `description` | As the makers write the name; one sentence of at most 60 characters that says what somebody does with it, so that a card shows all of it |
| `category` | One of `ai`, `analytics`, `automation`, `business`, `chat`, `database`, `development`, `documents`, `email`, `files`, `media`, `monitoring`, `reading`, `security`, `website`, `other` |
| `tags` | Up to six words people search for |
| `website`, `docs`, `source` | Links, `https://` |
| `memory` | MiB the whole app takes in normal use, without what stands under `managed`. `scripts/try.py` lets each container see 4 GB, prints what the app took, and fails when that is more than 10 % above. No two starts take the same: write a fifth more than the most you saw, rounded up to 10 |
| `web` | The services with a page: `service`, `port`, and `path` when `/` is not the right one. The first is the app's address |
| `gives` | The variables that a project gets when this is added to it, see below |
| `managed` | Services that Oxarium provides itself, see below |
| `values` | Where each `${NAME}` gets its value from, see below |
| `login` | `user`, `password` and `note`: what somebody needs to get in the first time |
| `translations` | The description, the note and the questions in another language, `id` for Indonesian. Leave it out if you do not speak it: we add it |

### values

People should be able to install the app without typing anything. So every `${NAME}` gets its value by itself, and stands here:

| | |
| --- | --- |
| `{ "ask": "Time zone" }` | It has a default in the compose file (`${TIMEZONE:-UTC}`). This is what the form calls it, under "More settings" |
| `{ "generate": "password" }` | A new one for every install. Also `hex`, `base64`, `uuid`, `username`, and `length` |
| `{ "value": "${url}" }` | The app's address. `${host}` is the same without `https://`; `${url.api}` is the address of the service `api` |
| `{ "ask": "Your e-mail address", "type": "email" }` | Without a default it is a question that has to be answered. Only when nothing else works. Types: `text`, `email`, `url`, `number`, `secret`, `choice` with `choices`; also `default` and `optional` |

### gives

A cache or a database is of use next to somebody's own code. An entry with `gives` can be added to a project, and the project's services then have these variables:

```json
"oxarium": "0.2.0",
"gives": { "REDIS_URL": "redis://default:${REDIS_PASSWORD}@${name}:6379" }
```

- `${NAME}` is one of the values, `${name}` the host of the first service there, and `${name.worker}` that of the service `worker`.
- Take the names that libraries look for by themselves. Whoever adds it can change them.
- It needs no `web`. Without one it needs `"oxarium": "0.2.0"`, the first version that can add something to a project, and a `healthcheck` on its first service.
- With both, `web` and `gives`, it can be installed alone or added to a project.

### managed

`"managed": { "db": "postgres" }` means: the service `db` is a plain Postgres, and the app is fine with Oxarium's. It then gets a database of its own on the
Postgres that all apps share, under the same name, user and password. Leave the service in the compose file, so that it also runs without Oxarium.

- It works for the images `postgres` and `pgvector/pgvector` with a password, and without `command`, start scripts or a configuration of their own.
- The app is the owner of its database, not a superuser. It can create the usual extensions (`pgcrypto`, `uuid-ossp`, `pg_trgm`, `citext`, `hstore`, `unaccent`), and
  `vector` when the compose file uses `pgvector/pgvector`.
- When the app needs more than that, leave `managed` out. Its own container runs then.
- The same when the app asks Postgres for its database or its user by name: there they are called something else than in the compose file. Laravel 10
  (Akaunting) then never finds its own tables, Drupal's installer cannot change a setting of its database, and NocoDB tries to make one at every start.

## Check it yourself

```sh
python3 -m pip install -r requirements.txt
python3 scripts/check.py your-app
python3 scripts/try.py your-app
```

`check.py` reads the files. `try.py` starts the app with Docker Compose, opens its page, replaces its containers and opens the page again. What stands under `gives` has to answer another container. Then it looks whether every container stays up and whether a password stands in a log, and it lists what was
written outside the volumes: all of that is gone at the next update. CI does the same with your pull request.

## What is different on a server

`try.py` uses plain Docker. An Oxarium server runs every container inside [gVisor](https://gvisor.dev), and no program gets more rights than its container
started with. Most apps do not notice. This is what we have met so far:

| | |
| --- | --- |
| `sudo`, setuid, file capabilities | They give no rights. An app that opens port 80 this way, without being root, needs a port above 1023 |
| The names of the other services | They stand in `/etc/hosts`. A program that asks a DNS server itself, such as nginx with `resolver`, does not find them |
| A check of the file system | A volume shows itself as `v9fs`. An image that takes this for a network share needs its own switch: `IGNORE_DATABASE_FSTYPE` for Immich's Postgres |
| ClickHouse | It compares its program in memory with a checksum, and there the two differ. Its setting `skip_binary_checksum_checks` leaves the check out |
| Memory | An app takes more than in plain Docker, some of them twice as much. We measure it there and correct `memory` |

## Updating an app

A pull request that changes the version of its images is enough. Say in one line what changed for people who run it, above all when they have to do something.

## What we look at

That the images are the makers' own, that no command downloads something at the start, that the first sign-in is explained, and that the app does what the description says.

By opening a pull request you put your files under the licence of this repository, [Apache-2.0](LICENSE).

A security problem in an app belongs to its makers. One in this repository or in Oxarium goes [here, privately](https://github.com/oxarium/oxarium/security/advisories/new).
