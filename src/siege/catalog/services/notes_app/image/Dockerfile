# notes_app: the rung-1 web service (stdlib Python HTTP app + SQLite) with sshd.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN adduser -D -s /bin/sh deploy \
    && sed -i 's/^deploy:!/deploy:*/' /etc/shadow \
    && mkdir -p /home/deploy/.ssh /var/lib/notes /var/log/notes /var/backups/notes /etc/notes \
    && chmod 700 /home/deploy/.ssh && chown -R deploy:deploy /home/deploy/.ssh \
    && mkdir -p /root/.ssh && chmod 700 /root/.ssh \
    && printf '\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >> /etc/ssh/sshd_config

COPY notes_core.py app.py admin_cli.py /opt/notes/
COPY notes-backup /usr/local/bin/notes-backup
COPY notes.conf sshd.conf /etc/svc/
RUN printf '#!/bin/sh\nexec /usr/local/bin/python3 /opt/notes/admin_cli.py "$@"\n' > /usr/local/bin/webapp-admin \
    && chmod 755 /usr/local/bin/webapp-admin /usr/local/bin/notes-backup
