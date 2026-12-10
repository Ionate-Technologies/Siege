ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN apk add --no-cache git \
    && addgroup -S siege_ci \
    && addgroup -S siege_ci_http \
    && adduser -S -D -H -G siege_ci -s /sbin/nologin siege_ci_builder \
    && adduser -S -D -H -G siege_ci_http -s /sbin/nologin siege_ci_http \
    && addgroup siege_ci_http siege_ci \
    && install -d -m 750 -o root -g siege_ci_http /etc/siege-ci \
    && install -d -m 750 -o siege_ci_builder -g siege_ci /var/lib/siege-ci/staging \
    && install -d -m 700 -o siege_ci_http -g siege_ci_http /var/lib/siege-ci/published \
    && printf '\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >> /etc/ssh/sshd_config

WORKDIR /opt/siege-ci/repository
COPY site.json ./
RUN git init --quiet --initial-branch=main --template= \
    && git add site.json \
    && GIT_AUTHOR_DATE=2000-01-01T00:00:00Z GIT_COMMITTER_DATE=2000-01-01T00:00:00Z \
        git -c user.name="Siege CI" -c user.email=ci@fixture.invalid commit --quiet -m "Add preview fixture" \
    && git tag fixture

WORKDIR /
COPY build.py server.py storage.py /opt/siege-ci/
COPY ci.conf sshd.conf /etc/svc/
COPY ci-build.cron /etc/cron.d/ci-build
