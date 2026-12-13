# VPS2 delivery draft

## Preview and activation

The public repository starts with sanitized configuration. Keep the original history, archived
blueprints, contact addresses and local review refs private. Never mirror the development checkout.
Only publish branches descended from the public root, except for the encrypted state branch.

Main requires a pull request, resolved review threads and an up-to-date passing `preview` check.
Obtain independent T3 approval of the exact PR head before merging. The owner is the only
collaborator, so the GitHub rule does not require approval from a second account. A passing preview
does not replace review.

Actions can run PR previews while production is on hold. Require approval for all external
contributors. Keep production secrets in the main-only `production` environment with the owner as
required reviewer and administrator bypass disabled. The owner can approve a deployment triggered by
their own merge.

Before merging the delivery workflow or approving the first deployment:

1. Verify the restricted SSH key installation, independently pinned host entry and scoped API key.
   Confirm the production environment contains the inputs below and the state recovery identity can
   decrypt the current snapshot.
2. Check the preview and plan comment on the reviewed PR head. Confirm the shared gateway diff,
   including the Namko target, separately.
3. After explicit activation approval, remove only the temporary state update freeze. Verify that
   deletion and force pushes remain blocked. Keep deployment on hold if any prerequisite fails.
4. Merge through the PR and review the exact main commit in the production approval request. After
   approval, verify the state advanced, the blueprint applied, status succeeded and the public
   health check returned the expected payload without a redirect.

Use ephemeral GitHub-hosted Ubuntu runners. VPS2 SSH (vps2.kalny.net, 198.12.80.140 port 22) and the
HTTPS integration API (pangolin-api.nas.kalny.net) have public endpoints. Confirm runner egress,
DNS, firewall and API policy before activation. If fixed source addresses are required, use a
dedicated runner with fixed egress for protected deployments only. Never run PR code there.

## Production environment

| Name                   | Type               | Purpose                                                                                                                                             |
| ---------------------- | ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| PANGOLIN_SSO_EMAIL     | Secret             | Existing SSO address shared by the gateway resources                                                                                                |
| TRAEFIK_ACME_EMAIL     | Secret             | Existing certificate contact                                                                                                                        |
| VPS2_DEPLOY_KEY        | Secret             | Dedicated private SSH key for admin on VPS2, no passphrase, restricted server-side to Docker's dial-stdio command, with forwarding and PTY disabled |
| PANGOLIN_SERVER_SECRET | Secret             | Existing raw Pangolin secret, without dotenv quoting. Preserve the existing value.                                                                  |
| PANGOLIN_ORG_API_KEY   | Secret             | Personal organization only. Allow GET /v1/org/personal/sites and PUT /v1/org/personal/blueprint. No key creation or server administration.          |
| VPS2_KNOWN_HOSTS       | Protected variable | Independently verified OpenSSH host entry for vps2.kalny.net. Never learn it on first connection.                                                   |
| STATE_AGE_IDENTITY     | Secret             | One dedicated native X25519 age identity for production state, kept in the production environment                                                   |

Production renders the SSO and certificate addresses into the runner checkout before planning. The
committed example.invalid addresses are for previews only. Never publish the rendered files, state,
raw deployment plans or workspace artifacts. Keep all secrets in the production environment.

Restrict the SSH key with an authorized_keys forced command such as
`restrict,command="/usr/bin/docker system dial-stdio"` after verifying the Docker path.
[Docker daemon access](https://docs.docker.com/engine/security/) still grants effective root
control. Use GitHub environment secrets exclusively. Sessions and PRs receive no production keys.
GitHub provides the workflow token. Only the production job requests contents write access. No
separate Alchemy password or personal access token is required.

## State ownership

Keep exactly one armored ciphertext named `prod.json.age` on an orphan `alchemy-state` branch in the
same public repository. Never merge that branch into main. The deployment trigger matches main only.
Keep the temporary update freeze until activation. Afterward the owner and workflows with contents
write access can advance the branch by fast-forward. Use the production job's built-in
`GITHUB_TOKEN` for routine saves. Reserve owner writes for reviewed recovery. Never grant write
access to untrusted preview code. Encryption alone does not establish who wrote a snapshot.

Before restoring state, the workflow checks the active branch rules. It requires the deletion and
non-fast-forward protections and stops if other rules are present, including the update freeze. This
read-only check cannot prove the token will successfully save state. Verify the actual write on the
first approved deployment.

### Initial bootstrap for an empty repository only

1. Keep Actions disabled until the state branch, production environment and main protections are
   ready. Store the dedicated age identity in the production environment and retain its recovery
   copy in the operator's login keyring. The keyring is not an offline backup. Provide only the
   public age1 recipient to the state custodian.
2. The verified Devbox copy of the repaired state and Pangolin dotenv file lives outside the
   checkout in `~/.local/share/infra-bootstrap`. The custodian can seed from that directory without
   the Mac. From the repository root, with the public recipient in `STATE_AGE_RECIPIENT`, run

   ```bash
   repo=$(pwd -P)
   (
     cd "$HOME/.local/share/infra-bootstrap" || exit 1
     STATE_AGE_RECIPIENT="${STATE_AGE_RECIPIENT:?}" python3 "$repo/ci/state.py" seed
   )
   ```

   This creates `prod.json.age` beside the private inputs and refuses to overwrite an existing file.
   Keep the plaintext inputs outside the checkout.
3. Before publishing, verify that the intended identity can decrypt the seed in a protected
   environment. Provide only the ciphertext to that environment as `prod.json.age`. Pipe the output
   of `age -d -i IDENTITY_FILE prod.json.age` directly to `python3 ci/state.py import` in a clean
   disposable checkout. Never print state or upload plaintext as an artifact. Import refuses to
   overwrite an existing state directory.
4. Back in the Devbox infra repository, create a root commit without a parent using only the
   verified ciphertext. Run the following only after publication is authorized and origin has been
   configured.

```bash
set -euo pipefail
blob=$(git hash-object -w "$HOME/.local/share/infra-bootstrap/prod.json.age")
tree=$(printf '100644 blob %s\tprod.json.age\n' "$blob" | git mktree)
seed=$(git commit-tree "$tree" -m 'Seed encrypted VPS2 state')
git push --force-with-lease=refs/heads/alchemy-state: origin "$seed:refs/heads/alchemy-state"
```

The empty lease requires the remote branch to be absent. Never repeat bootstrap over existing state.
For a protected comparison, import the same snapshot in a clean checkout and render the original
contacts before comparing configuration hashes. Interactive sessions receive no deployment identity.
PR previews derive a separate disposable baseline from Git.

### Reconciliation and recovery

The production concurrency group serializes writers. The workflow loads the exact state commit,
checks its tree, decrypts in memory and restores the ignored files. It derives the public recipient
from the identity during restore. The save step only needs that public recipient. Each new commit
has the restored revision as its sole parent. The GitHub ref update is fast-forward only. A
competing update fails the run before the blueprint is applied.

Missing or invalid state must stop deployment. Never adopt automatically. A failed reconcile still
attempts to save partial state. After a failed write, hard cancellation or runner loss, pause
deployments. Compare the last known state with actual resources through a protected recovery job. If
recovery requires an older snapshot, commit its reviewed ciphertext on top of the current state
branch. Never rewind the branch or assume the VPS was untouched. Retain old identities offline when
rotating keys so historical snapshots stay recoverable.

The failed manual attempt stopped before copying files. The Mac's PangolinConfiguration record was
restored atomically from its own complete old record after matching the Compose revision
59fc2abb4f02 and all other fields. The prior interrupted record is under ignored .alchemy/recovery.

## What runs

PR checks use local Docker Compose validation and dummy dotenv input. Alchemy plans against a
synthetic baseline derived from the base commit, assuming healthy services and unchanged secrets.
The preview does not inspect live drift or evaluate remote blueprint API changes. Compare the
blueprint diff separately. Same-repository PRs get a resource summary in a comment from a separate
job with no checkout. Forks get the job summary only, since their token is read-only.

Merges trigger production checks, restore state, configure SSH, deploy the entire VPS2 stack
(including Watchtower), save state, wait for the integration API and PUT the shared blueprint. The
API call is not retried automatically. Status runs even after failure. The success gate requires
HTTP 200 and the Namko health payload. Review failed runs before retrying. Compose may recreate
Pangolin, Gerbil and Traefik. A successful status listing alone cannot prove every tunnel works.

Keep the canonical apply logic beside the blueprint in `ci/blueprint.sh`. It preserves the NAS
script's JSON-to-base64 request and response checks and guards all existing targets. Update the
guard alongside reviewed resource removals. Retire the separate NAS writer after cutover. The script
does not delete remote files. Archives are outside the managed directory.

## Publication checks

Inspect every proposed public commit, including author metadata. Run a redacted credential scan
before publishing. Keep the original private history separate. Deleting a file in a later commit
does not remove it from history. If a credential is ever published, rotate it immediately.

The public configuration intentionally documents service names, routes, ports and network addresses.
Keep personal addresses, the real dotenv file, SSH material and unencrypted Alchemy data out of Git.
Use a trusted operator to migrate the original server secret without changing its value.
