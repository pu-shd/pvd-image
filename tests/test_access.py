"""No real Azure permissions or directory records are needed here."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest

import access

SUB, OID, AID = (str(UUID(int=i)) for i in (1, 2, 3))
RG = f"/subscriptions/{SUB}/resourceGroups/lab-rg"
BASE = RG + "/providers/Microsoft.DesktopVirtualization"
APP = BASE + "/applicationGroups/practice-desktop"
WS = BASE + "/workspaces/training"
ROLE = APP + "/providers/Microsoft.Authorization/roleAssignments/" + AID


class Azure:
    def __init__(self) -> None:
        self.app = {
            "applicationGroupType": "Desktop",
            "workspaceArmPath": WS,
            "hostPoolArmPath": BASE + "/hostPools/practice-pool",
        }
        self.rows = [
            {
                "principalId": OID,
                "principalType": "User",
                "scope": RG,
                "roleDefinitionId": access.LOGIN,
            }
        ]
        self.writes: list[tuple[str, ...]] = []
        self.publish = True
        self.security = True
        self.propagate = True

    def call(self, *args: str) -> object:
        if args[0] == "rest":
            assert args[1:4] == ("--method", "get", "--url")
            url = args[4]
            if url.startswith("https://graph.microsoft.com/"):
                return {"id": OID, "securityEnabled": self.security}
            if WS in url:
                return {
                    "id": WS,
                    "properties": {
                        "applicationGroupReferences": [APP] if self.publish else []
                    },
                }
            assert APP in url
            return {"id": APP, "properties": self.app}
        assert args[:2] == ("role", "assignment")
        if args[2] == "list":
            assert args[4] == APP
            return self.rows
        self.writes.append(args)
        if args[2] == "create":
            assert args[3:9] == (
                "--role",
                access.DESKTOP,
                "--scope",
                APP,
                "--assignee-object-id",
                OID,
            )
            if self.propagate:
                self.rows.append(
                    {
                        "principalId": OID,
                        "principalType": args[-1],
                        "scope": APP,
                        "roleDefinitionId": access.DESKTOP,
                        "id": ROLE,
                    }
                )
        else:
            assert args[2:] == ("delete", "--ids", ROLE)
            self.rows = [row for row in self.rows if row.get("id") != ROLE]
        return None


@pytest.fixture
def azure(monkeypatch: pytest.MonkeyPatch) -> Azure:
    for key, value in {
        "AVD_SUBSCRIPTION_ID": SUB,
        "AVD_RESOURCE_GROUP": "lab-rg",
        "AVD_WORKSPACE": "training",
        "AVD_HOST_POOL": "practice-pool",
        "AVD_APP_GROUP": "practice-desktop",
    }.items():
        monkeypatch.setenv(key, value)
    fake = Azure()
    monkeypatch.setattr(access, "az", fake.call)
    monkeypatch.setattr("access.time.sleep", lambda _: None)
    return fake


def test_personal_preview(azure: Azure, capsys: pytest.CaptureFixture[str]) -> None:
    """Default and explicit previews never write or print directory IDs."""
    for args in [["grant", "--me"], ["grant", "--dry-run"], ["status", "--me"]]:
        access.main(args, [OID])
    output = capsys.readouterr().out
    assert not azure.writes and OID not in output
    assert (
        "direct desktop=False" in output
        and "direct resource-group VM login=True" in output
    )


@pytest.mark.parametrize("flags", [["--me"], ["--group"], []])
def test_cycle(azure: Azure, flags: list[str]) -> None:
    """Revoke only the exact course role, preserving shared login and inherited rights."""
    azure.rows.append(
        {
            "principalId": OID,
            "principalType": "User",
            "roleDefinitionId": access.DESKTOP,
            "scope": RG,
        }
    )
    before = azure.rows.copy()
    for operation in ["grant", "grant", "revoke", "revoke"]:
        access.main([operation, "--apply", *flags], [OID, OID])
    assert azure.rows == before
    assert [x[2] for x in azure.writes] == ["create", "delete"]
    assert azure.writes[0][-1] == ("Group" if flags == ["--group"] else "User")


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "wrong-pool",
        "wrong-workspace",
        "remote-app",
        "group",
        "malformed",
        "empty",
    ],
)
def test_fail_closed(azure: Azure, bad: str) -> None:
    """Validate the complete input and the published target before granting anything."""
    ids = [OID]
    if bad == "missing":
        azure.publish = False
    if bad == "wrong-pool":
        azure.app["hostPoolArmPath"] = BASE + "/hostPools/unrelated-pool"
    if bad == "wrong-workspace":
        azure.app["workspaceArmPath"] = WS + "2"
    if bad == "remote-app":
        azure.app["applicationGroupType"] = "RemoteApp"
    if bad == "group":
        azure.security = False
    if bad == "malformed":
        ids.append("invalid; command")
    if bad == "empty":
        ids = []
    with pytest.raises(SystemExit):
        access.main(["grant", "--group", "--apply"], ids)
    assert not azure.writes


def test_bad_assignment_id(azure: Azure) -> None:
    """An ID outside the desktop must never reach az role assignment delete."""
    access.main(["grant", "--me", "--apply"], [])
    azure.rows[-1]["id"] = ROLE.replace("practice-desktop", "different-desktop")
    with pytest.raises(SystemExit, match="Unexpected assignment"):
        access.main(["revoke", "--me", "--apply"], [])
    assert len(azure.writes) == 1


def test_missing_readback(azure: Azure) -> None:
    """Do not silently accept a successful CLI exit without the assignment."""
    azure.propagate = False
    with pytest.raises(SystemExit, match="Readback"):
        access.main(["grant", "--me", "--apply"], [])
    assert len(azure.writes) == 1


def test_cli_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Directory lookups use tenant-aware REST. Suppress CLI output containing identities."""
    monkeypatch.setenv("AVD_SUBSCRIPTION_ID", SUB)
    mocked = Mock(return_value=subprocess.CompletedProcess([], 1, "", OID))
    monkeypatch.setattr("access.subprocess.run", mocked)
    with pytest.raises(SystemExit) as error:
        access.az(
            "rest",
            "--method",
            "get",
            "--url",
            "https://graph.microsoft.com/v1.0/me?$select=id",
        )
    assert OID not in str(error.value)
    assert "--subscription" in mocked.call_args.args[0]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AVD_SUBSCRIPTION_ID", "not-a-guid"),
        ("AVD_RESOURCE_GROUP", "bad/group"),
        ("AVD_WORKSPACE", "REPLACE_WITH_WORKSPACE_NAME"),
        ("AVD_HOST_POOL", ""),
        ("AVD_APP_GROUP", "../another"),
    ],
)
def test_bad_config(
    azure: Azure, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Reject missing fields or resource-path injection before calling Azure."""
    monkeypatch.setenv(name, value)
    calls = Mock()
    monkeypatch.setattr(access, "az", calls)
    with pytest.raises(SystemExit):
        access.main(["grant", "--me", "--apply"], [])
    calls.assert_not_called()


@pytest.mark.parametrize(
    "flags",
    [
        ["grant", "--apply", "--dry-run"],
        ["status", "--apply"],
        ["grant", "--app"],
        ["grant", "--group", "--me"],
    ],
)
def test_ambiguous_flags(azure: Azure, flags: list[str]) -> None:
    """An abbreviated or conflicting flag must never enable live mode."""
    with pytest.raises(SystemExit):
        access.main(flags, [OID])
    assert not azure.writes


def test_conditional_role(azure: Azure) -> None:
    """Leave existing conditional and ambiguous assignments alone."""
    access.main(["grant", "--me", "--apply"], [])
    azure.rows[-1]["condition"] = "custom"
    with pytest.raises(SystemExit, match="conditional"):
        access.main(["revoke", "--me", "--apply"], [])
    assert len(azure.writes) == 1


def test_driver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run zsh and Python as an operator with just config and a fake az on PATH."""
    driver = Path(__file__).resolve().parents[1] / "access.sh"
    fake = tmp_path / "az"
    log = tmp_path / "calls"
    config = tmp_path / "private config.env"
    config.write_text(
        f'AVD_SUBSCRIPTION_ID="{SUB}"\nAVD_RESOURCE_GROUP="lab-rg"\n'
        'AVD_WORKSPACE="training"\nAVD_HOST_POOL="practice-pool"\n'
        'AVD_APP_GROUP="practice-desktop"\n'
    )
    fake.write_text(
        """#!/usr/bin/env python3
import json,sys,os
args=sys.argv[1:]
if args[:2] == ["account","show"]:
    sys.exit(0)
with open(os.environ["CALLS"],"a") as log:
    print(json.dumps(args),file=log)
"""
        + f"""
assert args[args.index("--subscription")+1]=={SUB!r}
if args[:3]==["role","assignment","list"]:
    print("[]")
elif args[:3]==["rest","--method","get"]:
    url=args[args.index("--url")+1]
    if "graph.microsoft.com/" in url:
        print(json.dumps(dict(id={OID!r})))
    elif {WS!r} in url:
        print(json.dumps(dict(id={WS!r}, properties=dict(applicationGroupReferences=[{APP!r}]))))
    else:
        assert {APP!r} in url
        print(json.dumps(dict(id={APP!r},properties=dict(applicationGroupType="Desktop",workspaceArmPath={WS!r},hostPoolArmPath={BASE!r}+"/hostPools/Practice-Pool"))))
else:
    sys.exit(2)
"""
    )
    fake.chmod(0o755)
    monkeypatch.setenv(
        "PATH",
        os.pathsep.join(
            [str(tmp_path), str(Path(sys.executable).parent), os.environ["PATH"]]
        ),
    )
    monkeypatch.setenv("CALLS", str(log))
    monkeypatch.setenv("AVD_CONFIG", str(config))
    monkeypatch.setenv("AVD_APP_GROUP", "stale")
    for args in [["grant"], ["grant", "--me", "--dry-run"], ["revoke", "--dry-run"]]:
        result = subprocess.run(
            [driver, *args],
            input=OID,
            text=True,
            capture_output=True,
            cwd=tmp_path,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert "Dry run" in result.stdout and OID not in result.stdout
    requests = [json.loads(line) for line in log.read_text().splitlines()]
    assert requests and all(
        call[:3] in (["rest", "--method", "get"], ["role", "assignment", "list"])
        for call in requests
    )
    config.write_text(config.read_text().split("AVD_APP_GROUP=")[0])
    failure = subprocess.run(
        [driver, "grant", "--me", "--apply"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert failure.returncode != 0 and "AVD_APP_GROUP" in failure.stderr
    assert len(log.read_text().splitlines()) == len(requests)
