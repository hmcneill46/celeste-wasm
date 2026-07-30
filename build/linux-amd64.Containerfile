FROM mcr.microsoft.com/dotnet/sdk:10.0.103-noble-amd64@sha256:b1ae36d53ae3803280431dc4b67ebdcc29ffb20c09a40748de154b584c05b259

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        libdigest-sha-perl \
        mono-devel \
        perl \
        python3 \
        unzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
