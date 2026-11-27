FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl ca-certificates tar && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN curl -L "https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_linux_amd64" -o /usr/local/bin/go2rtc && \
    chmod +x /usr/local/bin/go2rtc && \
    curl -L "https://github.com/fatedier/frp/releases/download/v0.61.0/frp_0.61.0_linux_amd64.tar.gz" -o /tmp/frp.tar.gz && \
    tar -xzf /tmp/frp.tar.gz --strip-components=1 -C /usr/local/bin frp_0.61.0_linux_amd64/frps && \
    chmod +x /usr/local/bin/frps && \
    rm -f /tmp/frp.tar.gz

COPY server.py /app/server.py

EXPOSE 10000
CMD ["python3", "-u", "/app/server.py"]
