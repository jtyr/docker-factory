# syntax=docker/dockerfile:1

# ProNestheus (grdl/pronestheus publishes amd64-only images). Static Go binary
# cross-compiled on the native build platform (no emulation) into a distroless
# runtime that ships CA certs (needed for the HTTPS SDM API) and runs as non-root.

FROM --platform=$BUILDPLATFORM golang:1.23 AS build
ARG PRONESTHEUS_VERSION=v1.1.0
ARG TARGETARCH
RUN git clone --depth 1 -b "${PRONESTHEUS_VERSION}" \
      https://github.com/grdl/pronestheus.git /src
WORKDIR /src
RUN CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH}" \
      go build -trimpath -o /pronestheus ./cmd/pronestheus

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /pronestheus /pronestheus
EXPOSE 9777
ENTRYPOINT ["/pronestheus"]
