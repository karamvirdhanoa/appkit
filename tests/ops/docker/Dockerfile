# A tiny made-up app image for the opt-in Docker tests of backup and restore
# (tests/ops/test_backup_restore_docker.py). It holds only the kit's database steps
# and a made-up stand-in for manage.py, and runs as a non-root user, as a real app
# made from the template does. Never used outside those tests.
FROM python:3.14-slim

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir /data && chown app /data

WORKDIR /srv
COPY appkit/__init__.py appkit/__init__.py
COPY appkit/ops/__init__.py appkit/ops/__init__.py
COPY appkit/ops/db_steps.py appkit/ops/db_steps.py
COPY tests/ops/docker/tiny_manage.py manage.py

USER app
CMD ["python", "manage.py", "serve"]
