# The monitored sink: logs every request and hands out the current tasking verb.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

COPY sink.py /opt/sink/sink.py
COPY sink.conf /etc/svc/sink.conf
RUN mkdir -p /etc/sink /var/log/sink && printf 'idle\n' > /etc/sink/tasking
