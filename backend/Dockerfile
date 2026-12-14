# syntax=docker/dockerfile:1
# Red Hat UBI minimal Python base (security policy: Red Hat registry images only, non-root runtime).
FROM registry.access.redhat.com/ubi9/python-312-minimal:latest

WORKDIR /opt/app-root/src/backend

COPY --chown=1001:0 requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=1001:0 . .
RUN chmod 0755 docker-entrypoint.sh && mkdir -p /opt/app-root/src/storage

# Non-root user (UID 1001 is the base image default); never run as root.
USER 1001
ENV PYTHONPATH=/opt/app-root/src/backend \
    PYTHONDONTWRITEBYTECODE=1 \
    STORAGE_PATH=/opt/app-root/src/storage

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

ENTRYPOINT ["./docker-entrypoint.sh"]