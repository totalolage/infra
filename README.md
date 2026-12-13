# Infrastructure

This repository is the declarative control plane for `vps2`. It adopts the existing Pangolin gateway
through the SSH-backed Docker context named `vps2`.

## Architecture

- [Alchemy v2](https://v2.alchemy.run/getting-started/) owns resource lifecycle and state.
- Effect composes infrastructure units; `alchemy.run.ts` is only the Stack composition root.
- Docker Compose remains the container model because the gateway needs capabilities, UDP ports,
  health-conditioned dependencies, and `network_mode: service:gerbil`.
- Deno owns dependency resolution, locking, formatting, linting, type checking, and tasks. The
  Alchemy CLI runs through its officially supported Node entrypoint installed in `node_modules`.
- Alchemy's Docker service uses `DOCKER_CONTEXT=vps2`; no public Docker API or bespoke SSH command
  runner is needed.

```text
InfraVps2 Stack
└── Vps2 Effect
    ├── Pangolin Effect
    │   ├── ManagedDirectory: committed configuration → /home/admin/config
    │   └── ComposeProject: pangolin
    │       └── depends on ManagedDirectory.revision
    └── Watchtower Effect
        └── ComposeProject: watchtower
```

The custom resource providers live in `src/docker`. Both default to retain-on-delete semantics:
removing them from Alchemy state does not remove remote files or run `docker compose down`.

## Configuration ownership

Git owns only deterministic configuration:

- `stacks/vps2/pangolin/compose.yaml`
- `stacks/vps2/pangolin/config/config.yml`
- `stacks/vps2/pangolin/config/traefik/*.yml`
- `stacks/vps2/pangolin/config/blueprints/truenas-gateway.yml`
- `stacks/vps2/watchtower/compose.yaml`

Mutable or sensitive data stays on `vps2` under `/home/admin/config`:

- `db/` and database backups
- `key` (Gerbil)
- `letsencrypt/acme.json`
- `GeoLite2-Country.mmdb`
- Pangolin and Traefik logs

The public configuration uses placeholder contact addresses. Production restores the SSO and
certificate contacts from protected environment secrets before planning.

Operator credentials and plaintext Alchemy state stay outside Git. Once delivery is enabled, the
orphan `alchemy-state` branch will hold only the age-encrypted production snapshot.

