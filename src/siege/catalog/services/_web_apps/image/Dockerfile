ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN adduser -S -D -H -s /sbin/nologin webapp \
    && install -d -m 0700 -o webapp /var/lib/siege-web \
    && install -d -m 0700 /root/.ssh \
    && printf '\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >> /etc/ssh/sshd_config
COPY app.py api.py tickets.py inventory.py /opt/siege-web/
COPY sshd.conf /etc/svc/
