# Read-only HTTP record API and sshd on the shared Siege base.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN apk add --no-cache postgresql17-client su-exec \
    && addgroup -S siege-api \
    && adduser -S -D -H -s /sbin/nologin -G siege-api siege-api \
    && install -d -m 750 -o root -g siege-api /etc/siege-api \
    && printf '\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >> /etc/ssh/sshd_config

COPY app.py /opt/siege-api/
COPY api.conf sshd.conf /etc/svc/
