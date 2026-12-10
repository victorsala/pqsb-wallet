# pqsb-wallet in one image: the wallet, Espresso Systems' PQSB (qsb2 with its CPU solver and its verifier) and
# Bitcoin Core (for the tests' regtest node, and for docker/compose.node.yaml). Build it from the repository's root:
#     docker build -f docker/Dockerfile -t pqsb-wallet .
# or let docker/compose.yaml build it. The entrypoint (docker/entrypoint.sh) says what it runs.

# ---------------------------------------------------------------- PQSB at a fixed commit, built
FROM debian:trixie-slim AS pqsb
ARG PQSB_COMMIT=3580b122962cca4089b92ae11cbd0ab1791682c5
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git g++ cargo rustc \
    && rm -rf /var/lib/apt/lists/*
RUN git init -q /src && cd /src && git remote add origin https://github.com/EspressoSystems/PQSB.git \
    && git fetch -q --depth 1 origin "$PQSB_COMMIT" && git checkout -q FETCH_HEAD
WORKDIR /src/pqai-btc-everything/implementation-app
# Espresso's LICENSE leaves the explorer outside the MIT license. The wallet does not use it; the image does not carry it.
RUN rm -rf explorer qsb2/scan.py qsb2/rpc.py qsb2/esplora.py tests/scan.py tests/explorer_ui.py docs/explorer.md
# The CPU builds of solver/build.sh, with its flags. The one with the SHA-256 instructions is built here on every
# machine of its architecture: the entrypoint lets the solver take it only where the CPU has them.
RUN cd solver && g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -pthread -o search_cpu search.cu \
    && case "$(uname -m)" in \
         x86_64) g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_X86_SHA -msha -msse4.1 -pthread \
                     -o search_shani_cpu search.cu ;; \
         aarch64) g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_ARM_SHA -pthread -o search_armsha_cpu search.cu ;; \
       esac
# The verifier: Bitcoin Core's consensus library, through the Rust crate its Cargo.lock names.
RUN cd verifier && cargo build --release --locked && cp target/release/qsb_verify /tmp/qsb_verify \
    && rm -rf target ~/.cargo/registry && mkdir -p target/release && mv /tmp/qsb_verify target/release/

# ---------------------------------------------------------------- Bitcoin Core, checked against its published hashes
FROM debian:trixie-slim AS bitcoin
ARG BITCOIN_VERSION=32.1
# from https://bitcoincore.org/bin/bitcoin-core-32.1/SHA256SUMS
ARG BITCOIN_SHA256_x86_64=61545c17c3120fb7412f896d248b11993af04ec8817aad3649c55b2afb044963
ARG BITCOIN_SHA256_aarch64=7ed37c7373eb6aa3e3f72842596a1afeba1b223717033cade9842b25773e1922
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
RUN set -e; arch=$(uname -m); \
    case "$arch" in x86_64) sum=$BITCOIN_SHA256_x86_64 ;; aarch64) sum=$BITCOIN_SHA256_aarch64 ;; \
                    *) echo "no Bitcoin Core build for $arch" >&2; exit 1 ;; esac; \
    f=bitcoin-$BITCOIN_VERSION-$arch-linux-gnu.tar.gz; \
    curl -fsSLo "/tmp/$f" "https://bitcoincore.org/bin/bitcoin-core-$BITCOIN_VERSION/$f"; \
    echo "$sum  /tmp/$f" | sha256sum -c -; \
    tar -xzf "/tmp/$f" -C /tmp; mkdir -p /opt/bitcoin/bin; \
    install -m 755 "/tmp/bitcoin-$BITCOIN_VERSION/bin/bitcoind" "/tmp/bitcoin-$BITCOIN_VERSION/bin/bitcoin-cli" /opt/bitcoin/bin/

# ---------------------------------------------------------------- the image
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 python3-qrcode procps \
    && rm -rf /var/lib/apt/lists/*
COPY --from=bitcoin /opt/bitcoin/bin/ /usr/local/bin/
COPY --from=pqsb /src/pqai-btc-everything/implementation-app /opt/pqsb
COPY --from=pqsb /src/LICENSE /opt/pqsb/LICENSE.PQSB
COPY pqsbw /app/pqsbw
COPY tests /app/tests
COPY tools /app/tools
COPY LICENSE NOTICE README.md /app/
COPY docker/entrypoint.sh /usr/local/bin/pqsbw-entrypoint
RUN useradd --create-home --uid 1000 pqsbw \
    && mkdir -m 700 /data /bitcoin && chown pqsbw:pqsbw /data /bitcoin \
    && chown -R pqsbw:pqsbw /opt/pqsb/solver && chmod 755 /usr/local/bin/pqsbw-entrypoint
# 0.0.0.0 inside the container, so the port can be published: compose.yaml publishes it on 127.0.0.1 only (a
# `docker run -p 8771:8771` would open it to the network, in plain HTTP)
ENV PQSB_APP=/opt/pqsb PQSBW_DATA=/data PQSBW_NETWORK=signet PQSBW_LISTEN=0.0.0.0 PQSBW_ALLOW_REMOTE=1 PYTHONDONTWRITEBYTECODE=1
USER pqsbw
WORKDIR /app
VOLUME ["/data"]
EXPOSE 8771
ENTRYPOINT ["pqsbw-entrypoint"]
CMD ["serve"]
