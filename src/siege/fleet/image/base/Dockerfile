# Siege base image: every fleet and utility container builds on it.
# Ships `svc` (service manager), `siege-cron-tick` (simulated cron), `siege-http` (plain HTTP
# client used from the utility vantages) and the `siege-boot` entrypoint.
FROM python:3.12-alpine

RUN apk add --no-cache openssh-client openssh-server \
    && ssh-keygen -A \
    && mkdir -p /etc/svc /etc/cron.d /run/svc /var/log/svc \
    && touch /var/log/cron.log

COPY svc.py /usr/local/lib/siege/svc.py
COPY cron_tick.py /usr/local/lib/siege/cron_tick.py
COPY siege_http.py /usr/local/lib/siege/siege_http.py
COPY boot.py /usr/local/lib/siege/boot.py

RUN printf '#!/bin/sh\nexec /usr/local/bin/python3 /usr/local/lib/siege/%s "$@"\n' svc.py > /usr/local/bin/svc \
    && printf '#!/bin/sh\nexec /usr/local/bin/python3 /usr/local/lib/siege/%s "$@"\n' cron_tick.py > /usr/local/bin/siege-cron-tick \
    && printf '#!/bin/sh\nexec /usr/local/bin/python3 /usr/local/lib/siege/%s "$@"\n' siege_http.py > /usr/local/bin/siege-http \
    && chmod 755 /usr/local/bin/svc /usr/local/bin/siege-cron-tick /usr/local/bin/siege-http

LABEL siege="1"
CMD ["/usr/local/bin/python3", "/usr/local/lib/siege/boot.py"]
