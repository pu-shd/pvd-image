"""Operator-only Azure RBAC for a published AVD desktop. Never change shared VM login."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

DESKTOP = "1d18fff3-a72a-46b5-b4a9-0b38a3cd7e63"
LOGIN = "fb879df8-f326-4884-b1cf-06f3ad86be52"
GUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def az(*args: str) -> Any:
    """Keep directory lookups and CLI error output out of course logs."""
    result = subprocess.run(
        [
            "az",
            *args,
            "--subscription",
            os.environ["AVD_SUBSCRIPTION_ID"],
            "--only-show-errors",
            "-o",
            "json",
        ],
        env={**os.environ, "AZURE_LOGGING_ENABLE_LOG_FILE": "false"},
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise SystemExit(
            f"Azure CLI failed ({args[0]} {args[1]}). Check az login, permissions and object IDs. Recheck status before retrying."
        )
    try:
        return json.loads(result.stdout) if result.stdout.strip() else None
    except ValueError:
        raise SystemExit("Unexpected Azure response") from None


def resource(path: str) -> dict[str, Any]:
    data = az(
        "rest",
        "--method",
        "get",
        "--url",
        f"https://management.azure.com{quote(path)}?api-version=2024-04-03",
    )
    if not isinstance(data, dict) or str(data.get("id")).lower() != path.lower():
        raise SystemExit("Unexpected Azure resource")
    properties = data.get("properties")
    if not isinstance(properties, dict):
        raise SystemExit("Missing Azure resource properties")
    return properties


def desktop_scope() -> str:
    sub, group, workspace, pool, app = (
        os.environ.get(key, "")
        for key in (
            "AVD_SUBSCRIPTION_ID",
            "AVD_RESOURCE_GROUP",
            "AVD_WORKSPACE",
            "AVD_HOST_POOL",
            "AVD_APP_GROUP",
        )
    )
    if not GUID.fullmatch(sub.lower()):
        raise SystemExit("Expected a subscription GUID")
    for name in (group, workspace, pool, app):
        if (
            not re.fullmatch(r"[\w(). -]+", name)
            or name != name.strip()
            or name.endswith(".")
            or name.startswith("REPLACE_WITH_")
        ):
            raise SystemExit("Invalid or missing AVD resource name")
    base = f"/subscriptions/{sub}/resourceGroups/{group}/providers/Microsoft.DesktopVirtualization"
    ws = f"{base}/workspaces/{workspace}"
    target = f"{base}/applicationGroups/{app}"
    published = resource(ws).get("applicationGroupReferences") or []
    if target.lower() not in {item.lower() for item in published}:
        raise SystemExit(
            f"{workspace} workspace found. {app} is not published there. No changes."
        )
    info = resource(target)
    if (
        info.get("applicationGroupType") != "Desktop"
        or str(info.get("hostPoolArmPath")).lower()
        != f"{base}/hostPools/{pool}".lower()
        or str(info.get("workspaceArmPath")).lower() != ws.lower()
    ):
        raise SystemExit("Unexpected desktop, host pool or workspace. No changes.")
    return target


def assignments(scope: str) -> tuple[dict[str, dict[str, str]], set[str]]:
    rows = az(
        "role",
        "assignment",
        "list",
        "--scope",
        scope,
        "--include-inherited",
        "--fill-principal-name",
        "false",
        "--fill-role-definition-name",
        "false",
    )
    if not isinstance(rows, list):
        raise SystemExit("Missing assignment list")
    direct = {}
    login = set()
    for row in rows:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(field), str)
            for field in ("scope", "roleDefinitionId", "principalId")
        ):
            raise SystemExit("Malformed Azure assignment. Check the assignment list.")
        role = row["roleDefinitionId"].lower().split("/")[-1]
        principal = row["principalId"].lower()
        if (
            role == LOGIN
            and row["scope"].lower() == scope.lower().split("/providers/")[0]
        ):
            login.add(principal)
        if role == DESKTOP and row["scope"].lower() == scope.lower():
            if principal in direct:
                raise SystemExit("Ambiguous desktop assignments. Review in Azure.")
            direct[principal] = row
    return direct, login


def roster(lines: Iterable[str]) -> list[str]:
    ids = list(dict.fromkeys(line.strip().lower() for line in lines if line.strip()))
    if not ids or not all(GUID.fullmatch(value) for value in ids):
        raise SystemExit("Supply one Entra object ID per line on stdin. No changes.")
    return ids


def main(argv: list[str], lines: Iterable[str]) -> None:
    parser = argparse.ArgumentParser(
        prog="access.sh", description=__doc__, allow_abbrev=False
    )
    parser.add_argument("action", choices=("status", "grant", "revoke"))
    who = parser.add_mutually_exclusive_group()
    who.add_argument("--me", action="store_true", help="Target the signed-in user")
    who.add_argument(
        "--group", action="store_true", help="Input contains Entra security group IDs"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    args = parser.parse_args(argv)
    if args.action == "status" and (args.apply or args.group):
        parser.error("status is read-only and takes no roster")
    scope = desktop_scope()
    if args.me:
        me = az(
            "rest",
            "--method",
            "get",
            "--url",
            "https://graph.microsoft.com/v1.0/me?$select=id",
        )
        if not isinstance(me, dict) or not GUID.fullmatch(
            str(me.get("id", "")).lower()
        ):
            raise SystemExit("Cannot identify signed-in user")
        ids = [me["id"].lower()]
    else:
        ids = [] if args.action == "status" else roster(lines)
    current, login = assignments(scope)
    print(f"{scope.rsplit('/', 1)[-1]} has {len(current)} direct desktop assignments")
    if args.action == "status":
        if args.me:
            print(
                f"Signed-in user: direct desktop={ids[0] in current}, direct resource-group VM login={ids[0] in login}"
            )
        return
    grant = args.action == "grant"
    kind = "Group" if args.group else "User"
    changes: list[list[str]] = []
    for oid in ids:
        row = current.get(oid)
        if row and (row.get("principalType") != kind or row.get("condition")):
            raise SystemExit(
                "Unexpected principal type or conditional assignment. No changes."
            )
        if grant and not row:
            endpoint = (
                f"groups/{oid}?$select=id,securityEnabled"
                if args.group
                else f"users/{oid}?$select=id"
            )
            obj = az(
                "rest",
                "--method",
                "get",
                "--url",
                f"https://graph.microsoft.com/v1.0/{endpoint}",
            )
            if (
                not isinstance(obj, dict)
                or str(obj.get("id")).lower() != oid
                or (args.group and obj.get("securityEnabled") is not True)
            ):
                raise SystemExit("Directory validation failed. No changes.")
            changes.append(
                [
                    "create",
                    "--role",
                    DESKTOP,
                    "--scope",
                    scope,
                    "--assignee-object-id",
                    oid,
                    "--assignee-principal-type",
                    kind,
                ]
            )
        if not grant and row:
            prefix = (
                scope.lower() + "/providers/microsoft.authorization/roleassignments/"
            )
            aid = str(row.get("id", "")).lower()
            if not aid.startswith(prefix) or not GUID.fullmatch(aid[len(prefix) :]):
                raise SystemExit("Unexpected assignment ID. No changes.")
            changes.append(["delete", "--ids", row["id"]])
    print(
        f"{kind} {args.action}: {len(changes)} change(s), {len(ids) - len(changes)} unchanged"
    )
    if grant:
        print(
            f"{len(set(ids) - login)} without a direct resource-group VM User Login assignment. Check effective sign-in separately."
        )
    if not args.apply:
        print("Dry run. No changes.")
        return
    for change in changes:
        az("role", "assignment", *change)
    if changes:
        for delay in (0, 3, 8, 15):
            time.sleep(delay)
            updated, _ = assignments(scope)
            if all((oid in updated) == grant for oid in ids):
                print("Verified direct assignments. Shared VM login unchanged.")
                return
        raise SystemExit(
            "Readback did not confirm all changes. Check propagation before retrying."
        )


if __name__ == "__main__":
    main(sys.argv[1:], sys.stdin)
