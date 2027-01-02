#!/usr/bin/env bash
# build.sh

set -o errexit  # exit on error

pip install -r requirements.txt

python manage.py collectstatic --no-input

python -m compileall -q -f --invalidation-mode checked-hash apps refugis_lliures
