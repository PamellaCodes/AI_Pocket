#!/bin/bash
# Membuat folder cloud-bundle/ berisi HANYA file yang dibutuhkan server di cloud.
# Tidak menyertakan .env, database, rekaman suara, atau file cadangan.
set -e
cd "$(dirname "$0")"

rm -rf cloud-bundle
mkdir cloud-bundle
cp app.py audio_utils.py requirements.txt Procfile .python-version cloud-bundle/
cp -R webapp cloud-bundle/webapp
find cloud-bundle -name '.DS_Store' -delete

echo "Bundel siap di: $(pwd)/cloud-bundle"
ls -la cloud-bundle
