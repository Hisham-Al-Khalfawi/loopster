# Loopster worker image for LOOPSTER_SANDBOX=container (FEATURES § 1.3; experimental in 4.0).
# Build: sandbox.py image build [--claude-version X]   (tag = LOOPSTER_SANDBOX_IMAGE, default loopster-worker:4)
# Check: sandbox.py image check                         (the image exists and `claude --version` runs in it)
# The runner starts it as `docker|podman run --rm -i --init --user <uid>:<gid> … <image> claude -p …`; the
# repository is bind-mounted at the same path. No credentials are baked in: the token arrives at run time
# through an --env-file the runner deletes after the attempt.
ARG NODE_VERSION=24
FROM node:${NODE_VERSION}-bookworm-slim

ARG CLAUDE_CODE_VERSION=latest

# git, python3: what steps run; bubblewrap, socat: Claude Code's Bash sandbox inside the container
# (enableWeakerNestedSandbox); iptables, ipset, dnsutils: the optional default-deny firewall; util-linux:
# setpriv, to drop root after the firewall is set up.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git python3 bubblewrap socat ripgrep procps less \
      iptables ipset dnsutils util-linux \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force \
 && claude --version

# A non-root user. The runner passes --user <host uid>:<host gid>, which need not exist in /etc/passwd, so
# HOME is a fixed directory every uid can write (sticky, like /tmp).
RUN useradd --create-home --home-dir /home/worker --shell /bin/bash --uid 1001 worker \
 && chmod 1777 /home/worker
ENV HOME=/home/worker \
    DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1

COPY entrypoint.sh init-firewall.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/init-firewall.sh

USER worker
WORKDIR /home/worker
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["claude", "--version"]
