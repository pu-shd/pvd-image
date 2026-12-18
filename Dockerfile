# Test container for the AVD image-setup scripts.
#
# The Pester, zsh and Python tests run without Azure or a Windows host.
#
# PowerShell is installed from Microsoft's own release tarball rather than the
# mcr.microsoft.com/powershell image, which publishes no linux/arm64 variant -
# on Apple silicon that image only runs under emulation, where the Pester
# install reliably OOMs.
FROM debian:12.15-slim

ARG PS_VERSION=7.4.7
ARG PESTER_VERSION=5.6.1
ENV PESTER_VERSION=${PESTER_VERSION}

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      zsh curl ca-certificates libicu72 less \
 && rm -rf /var/lib/apt/lists/*

# Map Debian's arch name onto the one PowerShell releases use.
RUN set -eux; \
    deb_arch="$(dpkg --print-architecture)"; \
    case "$deb_arch" in \
      amd64) ps_arch=x64   ;; \
      arm64) ps_arch=arm64 ;; \
      *) echo "unsupported architecture: $deb_arch" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/PowerShell/PowerShell/releases/download/v${PS_VERSION}/powershell-${PS_VERSION}-linux-${ps_arch}.tar.gz"; \
    echo "installing PowerShell ${PS_VERSION} for ${ps_arch}"; \
    mkdir -p /opt/microsoft/powershell/7; \
    curl -fsSL "$url" -o /tmp/powershell.tar.gz; \
    tar zxf /tmp/powershell.tar.gz -C /opt/microsoft/powershell/7; \
    rm /tmp/powershell.tar.gz; \
    chmod +x /opt/microsoft/powershell/7/pwsh; \
    ln -sf /opt/microsoft/powershell/7/pwsh /usr/bin/pwsh; \
    pwsh --version

RUN pwsh -NoLogo -NonInteractive -Command \
      "Set-PSRepository PSGallery -InstallationPolicy Trusted; \
       Install-Module Pester -RequiredVersion \$env:PESTER_VERSION -Scope AllUsers -Force; \
       (Import-Module Pester -MinimumVersion 5.0 -PassThru).Version"

# Access runs on the operator machine with the Python standard library.
# Only linting, type checks and the offline Azure tests need dev dependencies.
RUN apt-get update && apt-get install -y --no-install-recommends python3
COPY --from=ghcr.io/astral-sh/uv:0.13.16 /uv /usr/local/bin/uv
WORKDIR /work
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-python-downloads --python /usr/bin/python3
COPY . /work

RUN chmod +x /work/run-tests.sh /work/deploy.sh /work/update.sh /work/teardown.sh \
             /work/repair.sh /work/shortcuts.sh /work/pykx.sh /work/common.sh /work/access.sh \
             /work/tests/test_deploy.zsh /work/tests/test_repair.zsh \
             /work/tests/test_shortcuts.zsh /work/tests/test_teardown.zsh \
             /work/tests/test_pykx.zsh \
             /work/tests/mocks/az

ENTRYPOINT ["/work/run-tests.sh"]
