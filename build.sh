#!/usr/bin/env bash
# Render runs this file when building the site.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input

# Creates the admin account from the DJANGO_SUPERUSER_* variables (skipped if it already exists).
python manage.py createsuperuser --noinput || true
