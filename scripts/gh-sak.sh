#!/usr/bin/env bash
export GH_TOKEN=$(gh auth token --user saksham-991 2>/dev/null)
exec gh "$@"
