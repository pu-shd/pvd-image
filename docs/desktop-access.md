# Manage access to a published desktop

Use `access.sh` from the operator machine to inspect, grant or revoke direct
**Desktop Virtualization User** assignments on one Azure Virtual Desktop
application group. The image VM can be off. No guest script runs.

## Setup

Use zsh, Python 3.11+ on PATH as `python3` (standard library only) and
Azure CLI (tested command syntax for 2.90). Sign in interactively with
`az login`. Use a trusted private zsh config selected with `AVD_CONFIG`, or
copy `config.env.example` to the ignored `config.env`. Set all five values.

| Variable | Value |
|---|---|
| AVD_SUBSCRIPTION_ID | Subscription GUID |
| AVD_RESOURCE_GROUP | Resource group containing all three resources |
| AVD_WORKSPACE | Workspace publishing the desktop |
| AVD_HOST_POOL | Pool serving that desktop |
| AVD_APP_GROUP | Desktop application group name |

The command checks the workspace publication, group type and both resource
links before using that scope. It never provisions resources. The account
needs read access to the workspace, application group and role assignments.
Microsoft Graph lookups validate the signed-in user and new grant recipients.
Applying changes requires role assignment write or delete permission at the
application group. A successful preview only proves the reads worked.

## Check one account

```zsh
./access.sh status
./access.sh status --me
./access.sh grant --me --dry-run
```

A private `pvd` wrapper can forward `./pvd access status --me` to
`access.sh status --me` with its own `AVD_CONFIG`. See the [wrapper example](../README.md#more-than-one-image-or-config-in-its-own-repo).

If the signed-in account has no direct desktop assignment and a test is
authorized, run `./access.sh grant --me --apply`. Check status again and
compare with the management console after refreshing it. Undo only a grant
created for this test. Preview with `./access.sh revoke --me --dry-run`,
then run `./access.sh revoke --me --apply` and check status.

## Rosters

For courses using Canvas, the [Enrollments API](https://developerdocs.instructure.com/services/canvas/resources/enrollments#method.enrollments_api.index)
can supply the student roster. Select the course for the intended term and
retrieve all pages of
`GET /api/v1/courses/:course_id/enrollments?type[]=StudentEnrollment&state[]=active`.
Match each active student to a unique Entra account. Set aside missing or
ambiguous matches for review and use the verified Entra object IDs in
`add.txt` for the grant preview below. Prepare this list separately from
`access.sh`. Keep API tokens and enrollment data out of source control and logs.

Use one Entra object ID per line. Keep files outside the checkout and image.
Use separate inputs for users and security groups. Blank lines and duplicate
IDs are ignored. Output summarizes counts without listing principals.

```zsh
./access.sh grant --dry-run < "$HOME/rosters/add.txt"
./access.sh revoke --dry-run < "$HOME/rosters/remove.txt"
./access.sh grant --group --dry-run < "$HOME/rosters/groups.txt"
```

Preview is the default. Replace `--dry-run` with `--apply` after reviewing
the counts. The driver validates the whole request before the first write.
It skips unchanged entries and only deletes a matching direct assignment
by its exact ID. Writes run sequentially and are checked by reading Azure
again. On error, some changes may have succeeded. Allow time for propagation
and repeat the preview before retrying.

Direct counts exclude inherited and indirect access. The VM User Login
diagnostic checks only direct assignments at the resource group. Verify
effective sign-in separately. This driver never changes VM login roles,
directory membership or assignments on other desktops.
