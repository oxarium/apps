# Oxarium apps

Apps for [Oxarium](https://github.com/oxarium/oxarium), installed with one click. Each one is a plain `docker-compose.yml` with a small
`oxarium.json` beside it, and everybody can add theirs.

> **Not in a release yet.** The app store comes with the version after 0.1.0. Until then every app here starts with plain Docker Compose.

<!-- apps -->

| | App | |
| --- | --- | --- |
| <img src="apps/listmonk/logo.svg" width="24" height="24" alt=""> | [listmonk](apps/listmonk) | Newsletters and mailing lists, sent through your own SMTP server. |
| <img src="apps/miniflux/logo.svg" width="24" height="24" alt=""> | [Miniflux](apps/miniflux) | A quiet feed reader for RSS and Atom. |
| <img src="apps/n8n/logo.svg" width="24" height="24" alt=""> | [n8n](apps/n8n) | Connects your apps and automates work between them. |
| <img src="apps/umami/logo.svg" width="24" height="24" alt=""> | [Umami](apps/umami) | Website statistics without cookies. |
| <img src="apps/uptime-kuma/logo.svg" width="24" height="24" alt=""> | [Uptime Kuma](apps/uptime-kuma) | Watches your sites and services and tells you when one is down. |
| <img src="apps/vaultwarden/logo.svg" width="24" height="24" alt=""> | [Vaultwarden](apps/vaultwarden) | A password manager that works with the Bitwarden apps. |
| <img src="apps/wordpress/logo.svg" width="24" height="24" alt=""> | [WordPress](apps/wordpress) | A website or a blog, with themes and plugins. |

<!-- /apps -->

## Try one

You need Docker with Compose, and Python 3.

```sh
git clone https://github.com/oxarium/apps && cd apps
python3 -m pip install -r requirements.txt
python3 scripts/try.py umami --keep
```

It fills in the passwords, starts the app and tells you its address.

## Add yours

1. Copy a folder under [`apps/`](apps) that looks like your app.
2. Put in your compose file, your logo and what `oxarium.json` asks for.
3. Run `python3 scripts/check.py your-app` and `python3 scripts/try.py your-app`.
4. Open a pull request. CI checks the same rules, starts the app and opens its page.

[CONTRIBUTING.md](CONTRIBUTING.md) has the rules and every field.

## One Postgres for all of them

An app that needs Postgres says so in one line of `oxarium.json`:

```json
"managed": { "db": "postgres" }
```

Oxarium then does not start the `db` container. The app gets a database, a user and a password of its own on one Postgres that all apps of a
workspace share, and finds it under the same name. Its compose file does not change, and the tenth app does not bring a tenth Postgres.

## Licence

[Apache-2.0](LICENSE) for this repository. Each app has the licence of its makers. Names and logos belong to their owners and stand here only to
say which app is meant. What we took from others is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
