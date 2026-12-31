# Docker factory

This repository contains Docker images created by Jiri Tyr.

## Images

| Image            | Platforms    | Description                                      |
| ---------------- | ------------ | ------------------------------------------------ |
| `frigate-teflon` | arm64        | Frigate with NPU support for RK3588.             |
| `meari-bridge`   | amd64, arm64 | Meari battery cameras as a local MPEG-TS stream. |
| `pronestheus`    | amd64, arm64 | Prometheus exporter for Nest thermostats.        |

Images are published into the GHCR registry as
`ghcr.io/jtyr/docker/docker-factory/<image>`:

```bash
docker pull ghcr.io/jtyr/docker/docker-factory/pronestheus:1.1.0
```

The images are signed by [Cosign](https://docs.sigstore.dev/) and contain an
SBOM.

## Adding an image

Create a directory with the following files. The name of the directory is the
name of the image:

| File         | Description                                                    |
| ------------ | -------------------------------------------------------------- |
| `Dockerfile` | Definition of the image.                                       |
| `.version`   | Version of the image (e.g. `1.2.3`).                           |
| `.platforms` | Optional list of platforms, one per line. The default is both. |

The changed images are built and scanned in every pull request. A new version is
published when a change of the `.version` file is merged into the `main` branch.
The version is incremented by [`pre-commit`](https://pre-commit.com/) based on
the commit messages. Activate it in your clone like this:

```bash
pre-commit install
```

Renovate creates a separate pull request for every image and increments its
patch version, so updates of the dependencies are released automatically.

## Author

Jiri Tyr
