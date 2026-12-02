FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CPV_DATA_DIR=/data CPV_HOST=0.0.0.0 CPV_PORT=4434 \
    CPV_GLOBAL_DIR=/data/global_profile
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY cpinfo_viewer ./cpinfo_viewer
COPY deploy/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN pip install --no-cache-dir . && useradd --system --uid 8460 --home /data cpinfo && mkdir -p /data && chown cpinfo /data
EXPOSE 4434
VOLUME ["/data"]
# starts as root only to make /data writable, then drops to the data folder's owner (see the script)
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["cpinfo-viewer", "serve"]
