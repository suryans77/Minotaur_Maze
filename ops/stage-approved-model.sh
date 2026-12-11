#!/usr/bin/env bash
# Stage an approved model for MODE=promote of Jenkinsfile.model.
#
#   ops/stage-approved-model.sh [model-dir]       (default: minotaur/model)
#
# Copies model.txt and metadata.json, unchanged, to
# model/approved/<model_version>/ and writes SHA256SUMS next to them. The
# pipeline refuses the directory unless every file matches its checksum, the
# metadata's model_version equals the directory name, and the model is not a
# gate-test candidate. Nothing is trained, retrained or modified here.
#
# This only writes files in the working tree. Committing and pushing them (which
# starts the promote run) is a separate, deliberate step:
#   git add model/approved/<version> && git commit && git push
set -euo pipefail

cd "$(dirname "$0")/.."
src=${1:-minotaur/model}
[ -f "$src/model.txt" ] && [ -f "$src/metadata.json" ] \
    || { echo "no model.txt + metadata.json in $src" >&2; exit 2; }

version=$(python3 - "$src/metadata.json" <<'EOF'
import json, re, sys
meta = json.load(open(sys.argv[1]))
version = meta.get("model_version", "")
if not re.fullmatch(r"model-[A-Za-z0-9][A-Za-z0-9.-]{0,100}", version):
    sys.exit(f"model_version {version!r} is not model-<version>")
if meta.get("gate_test"):
    sys.exit(f"{version} is a gate-test candidate: never published")
print(version)
EOF
)

dest=model/approved/$version
if [ -e "$dest" ]; then
    if (cd "$dest" && sha256sum --check --strict --quiet SHA256SUMS) \
        && cmp -s "$src/model.txt" "$dest/model.txt" && cmp -s "$src/metadata.json" "$dest/metadata.json"; then
        echo "$dest already holds this model, unchanged"
        exit 0
    fi
    echo "$dest exists with other content: remove it first if it should be replaced" >&2
    exit 1
fi

mkdir -p "$dest"
cp "$src/model.txt" "$src/metadata.json" "$dest/"
(cd "$dest" && sha256sum model.txt metadata.json > SHA256SUMS && sha256sum --check --strict SHA256SUMS)
echo "staged $version in $dest (not committed)"
