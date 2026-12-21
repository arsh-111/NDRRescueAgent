#!/usr/bin/env bash
# Fetch the Dellivery pilot pack (brief, transcript, NDR events, sample conversations) into data/.
# Pack v1.1 was handed out as a zip with no public URL: drop it into data/ (any name ending in
# dellivery_pack_v1.1.zip) or set PACK_URL. v1.1 data files are byte-identical to v1 (docs/data-notes.md).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data
ZIP=$(ls data/*dellivery_pack_v1.1.zip 2>/dev/null | head -1 || true)
if [ -z "$ZIP" ]; then
  ZIP=data/dellivery_pack.zip
  URL="${PACK_URL:-https://github.com/neeraj0786/aiopen-r2-datasets/releases/download/dellivery-v1/dellivery_pack_v1.zip}"
  curl -fsSL "$URL" -o "$ZIP"
fi
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" data
head -1 data/README.md
ls -la data
