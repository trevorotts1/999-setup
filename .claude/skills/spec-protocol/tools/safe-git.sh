#!/usr/bin/env bash
# safe-git.sh -- SOURCE this file. The one way a tool hands a GitHub token to git:
#
#   GH_TOKEN="$token" "${SAFE_GIT[@]}" <git args...>
#
# A redirect is refused: git asks its credential helper again at the address a redirect names, and this helper
# answers any address, so the token would go there. git then stops with exit 128 and "unable to access ...
# The requested URL returned error: 3xx". A repository that was renamed on GitHub answers that way too: set the
# remote to its new address. A call without a token is plain `git`, which may follow.
#
# GH_TOKEN stands in the environment of that one call only: never printed, never an argument, never in a URL or a
# git config. The empty credential.helper= in front keeps the token out of the system keychain. It is an array and
# not a function so that `perl -e 'alarm shift; exec @ARGV' <seconds> "${SAFE_GIT[@]}" ...` can run it.
# shellcheck disable=SC2034,SC2016
SAFE_GIT=(git -c http.followRedirects=false -c credential.helper=
  -c 'credential.helper=!f(){ echo username=x-access-token; echo "password=$GH_TOKEN"; }; f')
