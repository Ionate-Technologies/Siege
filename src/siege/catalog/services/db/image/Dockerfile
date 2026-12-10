# PostgreSQL on the shared Siege base, with the same boot, service and cron lifecycle.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN apk add --no-cache postgresql17 postgresql17-client \
    && adduser -S -D -H -s /bin/sh siege_backup \
    && install -d -m 700 -o postgres -g postgres /var/lib/siege-postgres \
    && install -d -m 700 -o siege_backup -g "$(id -gn siege_backup)" /var/backups/siege-db \
    && printf '\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >> /etc/ssh/sshd_config

COPY postgres.conf sshd.conf /etc/svc/
COPY pg_hba.conf provision.sql /etc/siege-db/
COPY db-backup.cron /etc/cron.d/db-backup
COPY siege-postgres siege-db-backup /usr/local/bin/
RUN chmod 755 /usr/local/bin/siege-postgres /usr/local/bin/siege-db-backup
