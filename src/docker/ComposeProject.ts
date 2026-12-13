import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

import { Unowned } from "alchemy/AdoptPolicy";
import { isResolved } from "alchemy/Diff";
import * as Docker from "alchemy/Docker";
import * as Provider from "alchemy/Provider";
import { Resource } from "alchemy/Resource";
import * as Effect from "effect/Effect";

export interface ComposeProjectProps {
  projectName: string;
  composeFile: string;
  envFile?: string;
  expectedServices: string[];
  configurationRevision: string;
  /** Named containers that may be moved from a legacy Compose project. */
  takeOverContainers?: string[];
  deletePolicy: "retain" | "down";
}

export interface ComposeServiceState {
  name: string;
  service: string;
  status: Docker.Container.Status;
}

export interface ComposeProjectAttributes {
  projectName: string;
  configurationRevision: string;
  composeRevision: string;
  environmentRevision: string | undefined;
  services: ComposeServiceState[];
}

export interface ComposeProject extends
  Resource<
    "Infra.ComposeProject",
    ComposeProjectProps,
    ComposeProjectAttributes
  > {}

export const ComposeProject = Resource<ComposeProject>("Infra.ComposeProject");

const fileRevision = (path: string | undefined) =>
  path
    ? Effect.tryPromise(async () =>
      createHash("sha256").update(await readFile(resolve(path))).digest("hex")
    )
    : Effect.succeed(undefined);

export const ComposeProjectProvider = () =>
  Provider.effect(
    ComposeProject,
    Effect.gen(function* () {
      const docker = yield* Docker.Docker;

      const composeArgs = (props: ComposeProjectProps) => [
        "compose",
        "--project-name",
        props.projectName,
        "--file",
        resolve(props.composeFile),
        ...(props.envFile ? ["--env-file", resolve(props.envFile)] : []),
      ];

      const observe = Effect.fn(function* (
        projectName: string,
        configurationRevision: string,
        composeRevision: string,
        environmentRevision: string | undefined,
      ) {
        const result = yield* docker.run([
          "container",
          "ls",
          "--all",
          "--filter",
          `label=com.docker.compose.project=${projectName}`,
          "--format",
          "{{.Names}}",
        ]);
        const names = result.stdout.split("\n").map((name) => name.trim()).filter(Boolean);
        if (names.length === 0) return undefined;

        const services = yield* Effect.forEach(
          names,
          (name) =>
            docker.container.inspect(name).pipe(
              Effect.map((container) => ({
                name,
                service: container.Config.Labels?.["com.docker.compose.service"] ?? name,
                status: container.State.Status,
              })),
            ),
          { concurrency: "unbounded" },
        );

        return {
          projectName,
          configurationRevision,
          composeRevision,
          environmentRevision,
          services: services.sort((left, right) => left.service.localeCompare(right.service)),
        } satisfies ComposeProjectAttributes;
      });

      const takeOverLegacyContainers = Effect.fn(function* (props: ComposeProjectProps) {
        for (const name of props.takeOverContainers ?? []) {
          const container = yield* docker.container.inspect(name).pipe(
            Effect.catchReason("PlatformError", "NotFound", () => Effect.undefined),
          );
          if (
            container &&
            container.Config.Labels?.["com.docker.compose.project"] !== props.projectName
          ) {
            yield* docker.container.remove(name, true);
          }
        }
      });

      return ComposeProject.Provider.of({
        list: () => Effect.succeed([]),
        read: Effect.fn(function* ({ olds, output }) {
          const observed = yield* observe(
            olds.projectName,
            output?.configurationRevision ?? "unmanaged",
            output?.composeRevision ?? "unmanaged",
            output?.environmentRevision,
          );
          if (!observed) return undefined;
          return output ? observed : Unowned(observed);
        }),
        diff: Effect.fn(function* ({ news, output }) {
          if (!output || !isResolved(news)) return undefined;
          const composeRevision = yield* fileRevision(news.composeFile);
          const environmentRevision = yield* fileRevision(news.envFile);
          if (
            output.configurationRevision !== news.configurationRevision ||
            output.composeRevision !== composeRevision ||
            output.environmentRevision !== environmentRevision ||
            output.services.some((service) => service.status !== "running")
          ) {
            return { action: "update" as const };
          }
          return undefined;
        }),
        reconcile: Effect.fn(function* ({ news, output }) {
          const args = composeArgs(news);
          const composeRevision = yield* fileRevision(news.composeFile);
          const environmentRevision = yield* fileRevision(news.envFile);

          yield* docker.run([...args, "config", "--quiet"]);
          yield* docker.run([...args, "pull"]);
          yield* takeOverLegacyContainers(news);

          const revisionChanged = output?.configurationRevision !== news.configurationRevision ||
            output?.composeRevision !== composeRevision ||
            output?.environmentRevision !== environmentRevision;
          yield* docker.run([
            ...args,
            "up",
            "--detach",
            "--wait",
            "--wait-timeout",
            "180",
            ...(revisionChanged ? ["--force-recreate"] : []),
          ]);

          const observed = yield* observe(
            news.projectName,
            news.configurationRevision,
            composeRevision ?? "unmanaged",
            environmentRevision,
          );
          if (!observed) {
            return yield* Effect.fail(
              new Error(`Compose project ${news.projectName} has no containers after deployment`),
            );
          }

          const services = new Set(observed.services.map((service) => service.service));
          const missing = news.expectedServices.filter((service) => !services.has(service));
          if (missing.length > 0) {
            return yield* Effect.fail(
              new Error(`Compose project ${news.projectName} is missing: ${missing.join(", ")}`),
            );
          }

          return observed;
        }),
        delete: Effect.fn(function* ({ olds }) {
          if (olds.deletePolicy === "retain") return;
          yield* docker.run([...composeArgs(olds), "down"]);
        }),
      });
    }),
  );
