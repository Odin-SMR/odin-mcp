# Testing and releasing Odin MCP

GitHub Actions tests Odin MCP, publishes the wheel and source distribution to
[GitHub Releases](https://github.com/Odin-SMR/odin-mcp/releases), and deploys
the same wheel to the public Lambda in Stockholm.

## Continuous integration

Every branch push and pull request runs:

- Offline tests on CPython 3.10, 3.11, 3.12, 3.13 and 3.14 on Linux.
- The same tests on Python 3.13 on Windows and macOS.
- Gitleaks 8.30.1 against fetched Git history, with findings redacted.
- A wheel and source-distribution build, metadata checks, a strict archive file
  allowlist, package/source identity checks and SHA-256 checksums.
- Tests of the installed wheel outside the source checkout.

The matrix installs the checked-in lock using the selected interpreter. The
build uses the locked backend without build isolation. This tests the published
dependency versions; it is not a guarantee for every future dependency release.
No test should contact AWS or download observations. Archive and secret checks
complement human review; they cannot prove that every kind of sensitive text has
been identified.

## Local release checks

Use a clean source checkout and Python 3.13:

```sh
uv sync --locked --no-dev --group test --group build --python 3.13
uv run --no-sync python -m pytest tests -q
uv run --no-sync python -m build --no-isolation
uv run --no-sync python -m twine check --strict dist/*
uv run --no-sync python scripts/check_release.py
```

The `dist` directory must contain exactly one wheel and one `.tar.gz` source
distribution, plus the generated `SHA256SUMS`. Use a clean build directory for
each version; do not mix old and new packages. The archive checker requires
Python 3.11+ and compares bundled package files to the checkout. Its allowlist
excludes local environment and IDE configuration, downloaded data, plots, caches
and internal coordination files. It reports a rule name and file path rather
than printing a matching secret.

Before a public push, review `git diff --cached`, including new files, and scan
the prospective tree with Gitleaks. CI runs after a push, so it cannot prevent
the first exposure of a secret. Keep real credentials and observations outside
Git. If a credential is exposed, revoke/rotate it; removing its latest copy does
not erase it from history.

## Publish a version

1. Update `project.version` in `pyproject.toml`, refresh `uv.lock`, and review the
   source/reference changes. Versions use stable `MAJOR.MINOR.PATCH` numbers.
2. Merge the reviewed changes to `main` and wait for CI to pass.
3. Tag that commit and push the tag, for example:

   ```sh
   git tag -a v0.2.2 -m "Odin MCP 0.2.2"
   git push origin v0.2.2
   ```

The `Release` workflow reruns the complete CI workflow at the tag. After all
checks pass, it verifies that the tag exactly matches the package version and
points to a commit on `origin/main`. It rechecks the downloaded build artifacts
and publishes the wheel, source archive and `SHA256SUMS` together in a GitHub
release. Users can install a downloaded wheel or the versioned Git source.

Only the publish job has `contents: write`; test/build jobs have read access.
Checkout credentials are not retained. No long-lived token or Actions secret
needs to be added: publication uses GitHub's short-lived job token. Actions must
be enabled for the repository and its policy must permit the pinned actions.

Do not move published version tags or replace released files. Fix a defective
release by publishing a new version and documenting the correction. If a run
fails before publication, correct the cause and rerun the failed jobs; an
existing public release is not automatically overwritten.

## Hosted release deployment

After publishing the stable release, the tag workflow calls the reusable
`.github/workflows/deploy.yml` from `main`. Its build job checks the tag's main
ancestry and the published release assets, including source identity and
checksums. It builds the published wheel with the locked runtime dependencies
in a digest-pinned x86-64 Lambda Python 3.13 image, then exercises the hosted
handler with the container network disabled.

The promotion job assumes the dedicated role via GitHub OIDC. IAM checks the
immutable owner/repository IDs, a version tag and the reusable workflow on
`main`. Only this job can obtain the deployment credentials. The role can push
to the Odin MCP ECR repository and promote code for this one function.
Protect review access to `main`, the release workflows and release tags.
For runtime security updates, review the Dockerfile base digests, its pinned
Amazon Linux 2023 repository release, and `uv.lock`. Publish a new version and
check the ECR scan of the final image digest. The final image upgrades its RPMs
from the specified repository snapshot. [Amazon Linux deterministic updates](https://docs.aws.amazon.com/linux/al2023/ug/deterministic-upgrades.html)
[GitHub OIDC subject formats](https://docs.github.com/en/actions/reference/security/oidc)
· [IAM condition keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)

Promotions serialize across tags and skip a release older than the live alias.
For each newer release the workflow publishes a Lambda version from its ECR
digest, directly checks a bundled guidance call, then moves the `live` alias
with a revision precondition. A failed public guidance call restores the
previous version if the alias still has that revision. The ECR tag is immutable.
Record the image digest, Lambda version and GitHub release run for each rollout.

### First deployment

An operator provisions the two CloudFormation stacks. Use the existing GitHub
OIDC provider in account `991049544436`, the public `odin-smr.org` Route 53
zone, a free `mcp.odin-smr.org` record, and capacity for two reserved Lambda
executions. Select the approved named profile, then verify the account.

```bash
test -n "${AWS_PROFILE:?select your named Odin profile}" && test "$AWS_PROFILE" != default &&
  test "$(aws sts get-caller-identity --profile "$AWS_PROFILE" --query Account --output text)" = 991049544436
```

Continue after this check succeeds. Review and deploy the ECR repository and
release role before tagging the first release.

```bash
aws cloudformation deploy --profile "$AWS_PROFILE" --region eu-north-1 \
  --stack-name odin-mcp-bootstrap --template-file deploy/bootstrap.yml \
  --capabilities CAPABILITY_NAMED_IAM
```

To provision and verify the endpoint before publishing the first package release,
an operator can instead build a wheel using the validation steps above, run the
Docker build and offline probe from `.github/workflows/deploy.yml`, and push
that tested image under `bootstrap-<commit>` in the same ECR repository.
Initialize the service with that digest and `InitialReleaseTag=bootstrap`.
The first released image will be tested and promoted like subsequent releases.

For a first deployment from the release runner, the release pushes its image and prints the digest. The promotion job
can report a missing `live` alias while the service stack is being initialized.
Set `RELEASE_TAG` to that published tag and `HOSTED_ZONE_ID` to the verified
public zone. Use the pushed digest to create the service, then rerun the
promotion job so it checks the public endpoint. Future releases deploy automatically.

```bash
IMAGE_DIGEST=$(aws ecr describe-images --repository-name odin-mcp \
  --image-ids "imageTag=${RELEASE_TAG:?}" --profile "$AWS_PROFILE" --region eu-north-1 \
  --query 'imageDetails[0].imageDigest' --output text)
aws cloudformation deploy --profile "$AWS_PROFILE" --region eu-north-1 \
  --stack-name odin-mcp-service --template-file deploy/service.yml \
  --capabilities CAPABILITY_IAM --parameter-overrides \
  HostedZoneId="${HOSTED_ZONE_ID:?}" InitialImageDigest="$IMAGE_DIGEST" InitialReleaseTag="$RELEASE_TAG"
```

CloudFormation owns the infrastructure and seeds the initial code and alias.
Release promotion owns subsequent code and alias updates. Retain the original
`InitialImageDigest` and `InitialReleaseTag` parameters on infrastructure
updates. Review changes that replace the function, version or alias.

### Operating the anonymous endpoint

The Lambda reads public Odin files over HTTPS. Its execution role can only
write the function's log streams, with 14-day retention. The HTTP API's default
invoke hostname is disabled. Clients use the TLS custom domain and share a
route throttle of two requests per second with a burst of four. Two reserved
Lambda executions, a 26-second function timeout, the client budgets and a
15-second data-operation deadline limit concurrent work and archive transfers.
Watch API Gateway `Count`, `4xx` and `5xx`, Lambda `Errors`, `Throttles` and
`Duration`, and the account's cost alerts. API Gateway throttling is best effort.
Sustained anonymous traffic and upstream data transfer can still incur charges.
[API Gateway throttling](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-throttling.html)

For a manual rollback, read the current alias revision, identify a previously
verified numeric Lambda version and its release tag from deployment records,
and update both values atomically.

```bash
revision=$(aws lambda get-alias --function-name odin-mcp --name live \
  --profile "$AWS_PROFILE" --region eu-north-1 --query RevisionId --output text)
aws lambda update-alias --function-name odin-mcp --name live \
  --function-version "${PREVIOUS_VERSION:?}" --description "${PREVIOUS_TAG:?}" \
  --revision-id "$revision" --profile "$AWS_PROFILE" --region eu-north-1
python3 deploy/probe.py public
```

## Optional future PyPI publication

This repository currently publishes packages through GitHub Releases. It does
not claim or publish a PyPI project named `odin-mcp`. To add PyPI later, first
confirm ownership/availability of that project and configure a
[PyPI trusted publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/)
for this repository and a dedicated publish workflow/environment. Use OIDC and
an `id-token: write` permission only on that job; do not add a permanent PyPI API
token. The current GitHub-release installation path remains available meanwhile.

## Workflow dependency maintenance

All actions are pinned to full commit SHAs with their release versions in
comments. Gitleaks is a standalone CLI downloaded at a fixed version and checked
against a fixed SHA-256 digest, so its separate organizational action license is
not needed. Review new versions and verify their upstream tag/digest before
updating pins. Avoid executing pull-request code through `pull_request_target`
or granting write permissions to test jobs.

References: [GitHub Python workflows](https://docs.github.com/en/actions/tutorials/build-and-test-code/python),
[secure workflow usage](https://docs.github.com/en/actions/reference/security/secure-use),
[reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows),
[PyPA packaging guide](https://packaging.python.org/en/latest/tutorials/packaging-projects/),
[Gitleaks](https://github.com/gitleaks/gitleaks).
