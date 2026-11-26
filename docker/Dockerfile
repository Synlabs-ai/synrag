# synrag image from the published release (verified with SHA256SUMS); distroless runtime: glibc only, no shell.
#   docker build -t synrag:1.15.0 -f docker/Dockerfile .
FROM debian:12-slim AS fetch
ARG VERSION=1.15.0
ARG BASE=https://ai.synlabs.pro/download
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /out
RUN curl -fsSLO $BASE/SHA256SUMS \
 && curl -fsSLO $BASE/synrag-$VERSION-linux-x86_64 \
 && curl -fsSLO $BASE/synapse-v2.synm \
 && curl -fsSLO $BASE/rerank-v1.synr \
 && grep -E " (synrag-$VERSION-linux-x86_64|synapse-v2.synm|rerank-v1.synr)$" SHA256SUMS | sha256sum -c - \
 && mv synrag-$VERSION-linux-x86_64 synrag && chmod 755 synrag && mkdir -p data

FROM gcr.io/distroless/cc-debian12:nonroot
COPY --from=fetch /out/synrag /synrag
COPY --from=fetch /out/synapse-v2.synm /models/synapse.synm
COPY --from=fetch /out/rerank-v1.synr /models/rerank.synr
COPY --from=fetch --chown=65532:65532 /out/data /data
EXPOSE 7878
VOLUME ["/data"]
ENTRYPOINT ["/synrag"]
CMD ["serve", "--data", "/data", "--host", "0.0.0.0", "--port", "7878", "--student", "/models/synapse.synm"]
