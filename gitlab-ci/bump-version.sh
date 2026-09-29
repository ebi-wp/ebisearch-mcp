#!/bin/sh
# Works out and tags the next release version from commit messages, following
# the DocBot convention (Semantic Versioning, vMAJOR.MINOR.PATCH):
#
#   feat!: SEAR-123: ...   breaking change  -> next major  (v1.4.2 -> v2.0.0)
#   feat: SEAR-123: ...    new feature      -> next minor  (v1.4.2 -> v1.5.0)
#   patch: SEAR-123: ...   bug fix          -> next patch  (v1.4.2 -> v1.4.3)
#   anything else                           -> next minor
#
# The first release, when no version tag exists yet, counts up from v0.0.0.
# Usage in CI:  . gitlab-ci/bump-version.sh && get_new_version   (or bump_version)

set -eu

prepare_git() {
  git config --global --add safe.directory "${CI_PROJECT_DIR:-$PWD}"
  git config --global user.name "${GITLAB_USER_NAME:-ebisearch-mcp CI}"
  git config --global user.email "${GITLAB_USER_EMAIL:-noreply@ebi.ac.uk}"
  git fetch --quiet --prune --prune-tags --tags origin
}

get_new_version() {
  prepare_git
  message=$(git log -1 --pretty=%B)

  latest=$(git tag --list 'v*' --sort=v:refname | grep -v alpha | tail -n 1 || true)
  latest=${latest:-v0.0.0}
  echo "Latest version: ${latest}"

  numbers=${latest#v}
  major=$(echo "$numbers" | cut -d . -f 1)
  minor=$(echo "$numbers" | cut -d . -f 2)
  patch=$(echo "$numbers" | cut -d . -f 3)

  if echo "$message" | grep -qiE '^[a-z]+!: *sear-'; then
    echo "Breaking change: next major version"
    major=$((major + 1)); minor=0; patch=0
  elif echo "$message" | grep -qiE '^feat: *sear-'; then
    echo "New feature: next minor version"
    minor=$((minor + 1)); patch=0
  elif echo "$message" | grep -qiE '^patch: *sear-'; then
    echo "Bug fix: next patch version"
    patch=$((patch + 1))
  else
    echo "No version keyword found: next minor version"
    minor=$((minor + 1)); patch=0
  fi

  APP_VERSION="v${major}.${minor}.${patch}"
  echo "New version: ${APP_VERSION}"
  echo "APP_VERSION=${APP_VERSION}" > build.env
}

bump_version() {
  prepare_git
  echo "Tagging release ${APP_VERSION}"
  git tag -a "${APP_VERSION}" -m "Release ${APP_VERSION}"
  git push origin "${APP_VERSION}"
}
