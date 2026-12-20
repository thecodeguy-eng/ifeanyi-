#!/bin/bash

# install dependancies
pip install setuptools
pip install -r requirements.txt

# Run django commands
# Migrations are committed to the repo; never generate them during a deploy.
# The live app also applies pending migrations on startup (crypto_platform/auto_migrate.py).
python manage.py migrate
python manage.py createcachetable
python manage.py collectstatic --noinput