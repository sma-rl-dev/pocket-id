#!/usr/bin/env python3
"""Pocket ID deterministic seed (stdlib only).

Usage: tester-env-seed.py [--port 1411] [--container NAME] [--admin admin] {seed,verify}

Seed: creates a fixed set of users, user groups (+ memberships), OIDC
clients, API keys and one signup token via the admin session minted from a
one-time access token. Idempotent: existing records matched by username /
group name / client name / key name are reused and converged to the seed
spec, so re-running seed after reset (or twice) yields the same state.

Verify: asserts exact counts, names, flags, memberships and search/filter
behavior. Exits non-zero with a diagnostic on mismatch.
"""
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request

PORT = 1411
CONTAINER = "tester-env-pocket-id"
ADMIN = "admin"
BASE = f"http://localhost:{PORT}"

USERS = [
    # username, first, last, verified, admin, disabled, groups
    ("alice.meyer", "Alice", "Meyer", True, False, False, ["engineering"]),
    ("ben.okafor", "Ben", "Okafor", True, False, False, ["engineering"]),
    ("carla.ruiz", "Carla", "Ruiz", True, True, False, ["engineering", "finance"]),
    ("david.lindqvist", "David", "Lindqvist", True, False, False, ["engineering"]),
    ("emma.novak", "Emma", "Novak", False, False, False, ["operations", "finance"]),
    ("felix.weber", "Felix", "Weber", True, False, True, ["engineering"]),
    ("greta.silva", "Greta", "Silva", True, False, False, ["design"]),
    ("henrik.dahl", "Henrik", "Dahl", False, False, False, ["operations"]),
    ("ines.dubois", "Ines", "Dubois", True, False, False, ["design"]),
    ("jonas.peters", "Jonas", "Peters", True, False, True, ["operations"]),
    ("katja.larsen", "Katja", "Larsen", True, False, False, ["design"]),
    ("liam.obrien", "Liam", "Obrien", True, False, False, ["finance"]),
]

GROUPS = [
    ("Engineering", "engineering"),
    ("Design", "design"),
    ("Operations", "operations"),
    ("Finance", "finance"),
]

CLIENTS = [
    # id, name, description, callbacks, isPublic, pkce, restricted-to groups
    ("grafana", "Grafana", "Studio metrics dashboards",
     ["https://grafana.example.com/login/generic_oauth"], False, True, []),
    ("nextcloud", "Nextcloud", "Shared studio files",
     ["https://cloud.example.com/apps/user_oidc/code"], False, False, []),
    ("team-wiki", "Team Wiki", "Internal handbook (staff only)",
     ["https://wiki.example.com/oidc/callback"], True, True,
     ["engineering", "design"]),
    ("deploy-bot", "Deploy Bot", "First-party release automation",
     ["https://ci.example.com/auth/callback"], False, False, []),
]

API_KEYS = [
    ("terraform-sync", "Provisions OIDC clients from infrastructure code",
     "2027-06-01T00:00:00Z"),
    ("audit-export", "Quarterly access-review export",
     "2027-01-15T00:00:00Z"),
]

SIGNUP_TOKEN = {"ttl": "720h", "usageLimit": 10, "groups": ["engineering"]}


class Api:
    def __init__(self, base, container, admin):
        out = subprocess.run(
            ["docker", "exec", container, "/app/pocket-id",
             "one-time-access-token", admin],
            capture_output=True, text=True, check=True).stdout
        tok = re.search(r"lc/(\S+)", out).group(1)
        req = urllib.request.Request(
            f"{base}/api/one-time-access-token/{tok}", data=b"", method="POST")
        try:
            resp = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            raise SystemExit(f"session exchange failed: HTTP {e.code}: {e.read()[:200]}")
        cookies = [v for k, v in resp.headers.items() if k.lower() == "set-cookie"]
        m = re.search(r"access_token=([^;]+)", " ".join(cookies))
        if not m:
            raise SystemExit("session exchange returned no access_token cookie")
        self.headers = {"Content-Type": "application/json",
                        "Cookie": f"access_token={m.group(1)}"}
        self.base = base

    def call(self, method, path, body=None):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method, headers=self.headers)
        try:
            r = urllib.request.urlopen(req)
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {e.read()[:300]}")

    def get_all(self, path):
        _, body = self.call("GET", path + "?pagination[limit]=100")
        return body["data"], body["pagination"]


def seed(api):
    users, _ = api.get_all("/api/users")
    by_name = {u["username"]: u for u in users}
    for username, first, last, verified, admin, disabled, _ in USERS:
        want = {"username": username, "email": f"{username}@example.com",
                "firstName": first, "lastName": last,
                "displayName": f"{first} {last}", "isAdmin": admin,
                "emailVerified": verified, "disabled": disabled,
                "userGroupIds": []}
        if username not in by_name:
            _, created = api.call("POST", "/api/users", want)
            by_name[username] = created
            print(f"user created: {username}")
        else:
            cur = by_name[username]
            if any(cur.get(k) != want[k] for k in
                   ("email", "firstName", "lastName", "displayName",
                    "isAdmin", "emailVerified", "disabled")):
                _, updated = api.call("PUT", f"/api/users/{cur['id']}", want)
                by_name[username] = updated
                print(f"user converged: {username}")

    groups, _ = api.get_all("/api/user-groups")
    by_group = {g["name"]: g for g in groups}
    for friendly, name in GROUPS:
        if name not in by_group:
            _, g = api.call("POST", "/api/user-groups",
                            {"friendlyName": friendly, "name": name})
            by_group[name] = g
            print(f"group created: {name}")

    membership = {name: [] for _, name in GROUPS}
    for username, _, _, _, _, _, mgroups in USERS:
        for g in mgroups:
            membership[g].append(by_name[username]["id"])
    for friendly, name in GROUPS:
        _, detail = api.call("GET", f"/api/user-groups/{by_group[name]['id']}")
        current = sorted(u["id"] for u in detail.get("users", []))
        if current != sorted(membership[name]):
            api.call("PUT", f"/api/user-groups/{by_group[name]['id']}/users",
                     {"userIds": membership[name]})
            print(f"group members set: {name} ({len(membership[name])})")

    clients, _ = api.get_all("/api/oidc/clients")
    by_client = {c["name"]: c for c in clients}
    for cid, name, desc, cbs, public, pkce, restricted in CLIENTS:
        if name not in by_client:
            _, c = api.call("POST", "/api/oidc/clients",
                            {"id": cid, "name": name, "description": desc,
                             "callbackURLs": cbs, "isPublic": public,
                             "pkceEnabled": pkce})
            by_client[name] = c
            print(f"client created: {name}")
        if restricted:
            gids = [by_group[g]["id"] for g in restricted]
            _, detail = api.call("GET", f"/api/oidc/clients/{by_client[name]['id']}")
            current = sorted(g["id"] for g in detail.get("allowedUserGroups", []))
            if current != sorted(gids):
                api.call("PUT",
                         f"/api/oidc/clients/{by_client[name]['id']}/allowed-user-groups",
                         {"userGroupIds": gids})
                print(f"client restricted: {name} -> {restricted}")

    keys, _ = api.get_all("/api/api-keys")
    by_key = {k["name"]: k for k in keys}
    for name, desc, exp in API_KEYS:
        if name not in by_key:
            api.call("POST", "/api/api-keys",
                     {"name": name, "description": desc, "expiresAt": exp})
            print(f"api key created: {name}")

    tokens, _ = api.get_all("/api/signup-tokens")
    if not any(t["usageLimit"] == SIGNUP_TOKEN["usageLimit"] and
               t["usageCount"] == 0 for t in tokens):
        api.call("POST", "/api/signup-tokens",
                 {"ttl": SIGNUP_TOKEN["ttl"],
                  "usageLimit": SIGNUP_TOKEN["usageLimit"],
                  "userGroupIds": [by_group[g]["id"]
                                   for g in SIGNUP_TOKEN["groups"]]})
        print("signup token created")
    print("seed complete")


def check(cond, msg, failures):
    if not cond:
        failures.append(msg)
        print(f"VERIFY FAIL: {msg}")
    else:
        print(f"verify ok: {msg}")


def verify(api):
    failures = []
    users, pagination = api.get_all("/api/users")
    check(pagination["totalItems"] == 13,
          f"13 users total (admin + 12 seed), got {pagination['totalItems']}", failures)
    by_name = {u["username"]: u for u in users}
    for username, first, last, verified, admin, disabled, _ in USERS:
        check(username in by_name, f"user present: {username}", failures)
    check({u["username"] for u in users if u["disabled"]} == {"felix.weber", "jonas.peters"},
          "disabled users are felix.weber + jonas.peters", failures)
    check({u["username"] for u in users if u["isAdmin"]} == {"admin", "carla.ruiz"},
          "admins are admin + carla.ruiz", failures)
    check({u["username"] for u in users if not u["emailVerified"]} == {"admin", "emma.novak", "henrik.dahl"},
          "unverified users are admin + emma.novak + henrik.dahl", failures)
    check(by_name.get("carla.ruiz", {}).get("email") == "carla.ruiz@example.com",
          "carla.ruiz email stable", failures)

    _, body = api.call("GET", "/api/users?search=meyer&pagination[limit]=100")
    check([u["username"] for u in body["data"]] == ["alice.meyer"],
          "search 'meyer' hits alice.meyer only", failures)
    _, body = api.call("GET", "/api/users?search=zzz-no-such-user&pagination[limit]=100")
    check(body["pagination"]["totalItems"] == 0,
          "search miss returns 0 rows", failures)
    _, body = api.call("GET", "/api/users?filters[disabled][0]=true&pagination[limit]=100")
    check(body["pagination"]["totalItems"] == 2,
          "disabled filter returns 2 rows", failures)
    _, body = api.call("GET", "/api/users?filters[isAdmin][0]=true&pagination[limit]=100")
    check(body["pagination"]["totalItems"] == 2,
          "isAdmin filter returns 2 rows", failures)

    groups, gpag = api.get_all("/api/user-groups")
    check(gpag["totalItems"] == 4, f"4 groups, got {gpag['totalItems']}", failures)
    want_counts = {"engineering": 5, "design": 3, "operations": 3, "finance": 3}
    for g in groups:
        _, detail = api.call("GET", f"/api/user-groups/{g['id']}")
        members = sorted(u["username"] for u in detail.get("users", []))
        check(len(members) == want_counts.get(g["name"], -1),
              f"group {g['name']} has {want_counts.get(g['name'])} members ({','.join(members)})",
              failures)
    clients, cpag = api.get_all("/api/oidc/clients")
    check(cpag["totalItems"] == 4, f"4 OIDC clients, got {cpag['totalItems']}", failures)
    check({c["name"] for c in clients} == {c[1] for c in CLIENTS},
          "OIDC client names stable", failures)
    _, body = api.call("GET", "/api/oidc/clients?search=graf&pagination[limit]=100")
    check([c["name"] for c in body["data"]] == ["Grafana"],
          "client search 'graf' hits Grafana only", failures)
    wiki = next(c for c in clients if c["name"] == "Team Wiki")
    _, detail = api.call("GET", f"/api/oidc/clients/{wiki['id']}")
    check(sorted(g["name"] for g in detail.get("allowedUserGroups", [])) == ["design", "engineering"],
          "Team Wiki restricted to design + engineering", failures)

    keys, kpag = api.get_all("/api/api-keys")
    check(kpag["totalItems"] == 2, f"2 API keys, got {kpag['totalItems']}", failures)
    check({k["name"] for k in keys} == {"terraform-sync", "audit-export"},
          "API key names stable", failures)

    tokens, tpag = api.get_all("/api/signup-tokens")
    check(tpag["totalItems"] == 1, f"1 signup token, got {tpag['totalItems']}", failures)
    if tokens:
        check(tokens[0]["usageLimit"] == 10 and tokens[0]["usageCount"] == 0,
              "signup token usageLimit=10 usageCount=0", failures)
        check(sorted(g["name"] for g in tokens[0].get("userGroups", [])) == ["engineering"],
              "signup token grants engineering group", failures)

    if failures:
        raise SystemExit(f"verify failed ({len(failures)} checks)")
    print("verify complete: all seed checks passed")


def main():
    args = sys.argv[1:]
    mode = args[-1] if args and args[-1] in ("seed", "verify") else "seed"
    if "--port" in args:
        global PORT, BASE
        PORT = int(args[args.index("--port") + 1])
        BASE = f"http://localhost:{PORT}"
    if "--container" in args:
        global CONTAINER
        CONTAINER = args[args.index("--container") + 1]
    if "--admin" in args:
        global ADMIN
        ADMIN = args[args.index("--admin") + 1]
    api = Api(BASE, CONTAINER, ADMIN)
    (seed if mode == "seed" else verify)(api)


if __name__ == "__main__":
    main()
