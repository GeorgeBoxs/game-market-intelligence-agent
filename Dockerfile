FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CHARTHARBOR_HOME=/data
WORKDIR /app
RUN groupadd --gid 10001 harbor && useradd --uid 10001 --gid harbor --no-create-home harbor \
    && install -d -o harbor -g harbor -m 0700 /data
COPY chartharbor/ /app/chartharbor/
USER 10001:10001
VOLUME ["/data"]
ENTRYPOINT ["python", "-m", "chartharbor"]
CMD ["--help"]
