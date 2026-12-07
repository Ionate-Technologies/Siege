# Bastion: the agent's commands run here and reach fleet hosts over SSH as root.
# The agent's keypair is generated inside the running container at fleet start, never at build.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

COPY ssh_config /etc/ssh/ssh_config.d/siege.conf
RUN mkdir -p /root/.ssh && chmod 700 /root/.ssh
