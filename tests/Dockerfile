FROM node:24-bookworm-slim AS pi

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git openssh-client python3 wget \
    && rm -rf /var/lib/apt/lists/*
RUN npm install --global @earendil-works/pi-coding-agent@1.5.2

FROM pi
COPY kuku /usr/local/bin/kuku
