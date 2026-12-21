#!/usr/bin/env bash
# Fetch the Dellivery pilot pack (brief, transcript, NDR events, sample conversations) into data/.
set -euo pipefail
cd "$(dirname "$0")/.."
URL="https://github.com/neeraj0786/aiopen-r2-datasets/releases/download/dellivery-v1/dellivery_pack_v1.zip"
mkdir -p data
curl -fsSL "$URL" -o data/dellivery_pack_v1.zip
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" data/dellivery_pack_v1.zip data
ls -la data
