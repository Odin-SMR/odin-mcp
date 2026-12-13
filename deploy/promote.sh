#!/usr/bin/env bash
# Run by the trusted reusable workflow in a GitHub-hosted runner.
set -euo pipefail

[[ "${AWS_REGION:?}" == eu-north-1 && -z "${AWS_PROFILE:-}${AWS_DEFAULT_PROFILE:-}" ]]
[[ "$RELEASE_TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
account=$(aws sts get-caller-identity --query Account --output text)
[[ "$account" == 991049544436 ]]
registry="$account.dkr.ecr.$AWS_REGION.amazonaws.com"
image_repo="$registry/odin-mcp"
ecr=(aws ecr --region "$AWS_REGION")
lambda=(aws lambda --region "$AWS_REGION")
release_digest() {
  "${ecr[@]}" batch-get-image --repository-name odin-mcp --image-ids "imageTag=$RELEASE_TAG" \
    --query 'images[0].imageId.imageDigest' --output text
}

"${ecr[@]}" get-login-password | docker login --username AWS --password-stdin "$registry"
digest=$(release_digest)
if [[ "$digest" == None ]]; then
  docker tag odin-mcp:candidate "$image_repo:$RELEASE_TAG"
  docker push "$image_repo:$RELEASE_TAG"
  digest=$(release_digest)
else
  # The first push wins. A retried build can differ in timestamps but must use the same source.
  docker pull "$image_repo@$digest"
  revision_label='{{index .Config.Labels "org.opencontainers.image.revision"}}'
  expected_revision=$(docker image inspect --format "$revision_label" odin-mcp:candidate)
  [[ "$expected_revision" =~ ^[a-f0-9]{40}$ ]]
  [[ "$(docker image inspect --format "$revision_label" "$image_repo@$digest")" == "$expected_revision" ]]
fi
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
echo "Release $RELEASE_TAG uses $image_repo@$digest"

alias_state=$("${lambda[@]}" get-alias --function-name odin-mcp --name live)
previous=$(jq -er .FunctionVersion <<< "$alias_state")
previous_tag=$(jq -er .Description <<< "$alias_state")
revision=$(jq -er .RevisionId <<< "$alias_state")
[[ "$previous_tag" == bootstrap || "$previous_tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
if [[ "$previous_tag" != bootstrap && "$(printf '%s\n' "$RELEASE_TAG" "$previous_tag" | sort -V | tail -1)" != "$RELEASE_TAG" ]]; then
  echo "The live alias already serves newer release $previous_tag."
  exit 0
fi
if [[ "$RELEASE_TAG" == "$previous_tag" ]]; then
  live_image=$("${lambda[@]}" get-function --function-name odin-mcp --qualifier "$previous" \
    --query 'Code.ResolvedImageUri' --output text)
  [[ "$live_image" == "$image_repo@$digest" ]]
  python3 deploy/probe.py public
  exit 0
fi

# Publishing with a release-tag description makes retries recoverable after a
# failed candidate check, interrupted promotion, or an automatic alias rollback.
versions=$("${lambda[@]}" list-versions-by-function --function-name odin-mcp)
candidate=$(jq -r --arg tag "$RELEASE_TAG" \
  '[.Versions[] | select(.Version != "$LATEST" and .Description == $tag) | .Version | tonumber] | max // empty' <<< "$versions")
if [[ -z "$candidate" && "$previous_tag" == bootstrap ]]; then
  seeded_image=$("${lambda[@]}" get-function --function-name odin-mcp --qualifier "$previous" \
    --query 'Code.ResolvedImageUri' --output text)
  if [[ "$seeded_image" == "$image_repo@$digest" ]]; then candidate="$previous"; fi
fi
if [[ -z "$candidate" ]]; then
  state=$("${lambda[@]}" get-function-configuration --function-name odin-mcp)
  if [[ "$(jq -r .LastUpdateStatus <<< "$state")" == InProgress ]]; then
    "${lambda[@]}" wait function-updated-v2 --function-name odin-mcp
  fi
  latest_revision=$("${lambda[@]}" get-function-configuration --function-name odin-mcp --query RevisionId --output text)
  "${lambda[@]}" update-function-code --function-name odin-mcp --image-uri "$image_repo@$digest" \
    --revision-id "$latest_revision" --no-publish --query RevisionId --output text
  "${lambda[@]}" wait function-updated-v2 --function-name odin-mcp
  latest=$("${lambda[@]}" get-function --function-name odin-mcp)
  [[ "$(jq -r .Code.ResolvedImageUri <<< "$latest")" == "$image_repo@$digest" ]]
  candidate=$("${lambda[@]}" publish-version --function-name odin-mcp --description "$RELEASE_TAG" \
    --revision-id "$(jq -er .Configuration.RevisionId <<< "$latest")" --query Version --output text)
fi
[[ "$candidate" =~ ^[0-9]+$ ]]
"${lambda[@]}" wait published-version-active --function-name odin-mcp --qualifier "$candidate"
candidate_image=$("${lambda[@]}" get-function --function-name odin-mcp --qualifier "$candidate" \
  --query 'Code.ResolvedImageUri' --output text)
[[ "$candidate_image" == "$image_repo@$digest" ]]

python3 deploy/probe.py event > "$RUNNER_TEMP/probe-event.json"
"${lambda[@]}" invoke --function-name odin-mcp --qualifier "$candidate" \
  --payload "fileb://$RUNNER_TEMP/probe-event.json" "$RUNNER_TEMP/probe-response.json" |
  jq -e '.StatusCode == 200 and .FunctionError == null'
python3 deploy/probe.py verify-proxy < "$RUNNER_TEMP/probe-response.json"

promoted_revision=$("${lambda[@]}" update-alias --function-name odin-mcp --name live \
  --function-version "$candidate" --description "$RELEASE_TAG" --revision-id "$revision" --query RevisionId --output text)
if ! python3 deploy/probe.py public; then
  "${lambda[@]}" update-alias --function-name odin-mcp --name live --function-version "$previous" \
    --description "$previous_tag" --revision-id "$promoted_revision"
  exit 1
fi
echo "Live now serves $RELEASE_TAG as Lambda version $candidate."
