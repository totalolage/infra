import * as Effect from "effect/Effect";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { ComposeProject } from "../docker/ComposeProject.ts";
import { ManagedDirectory } from "../docker/ManagedDirectory.ts";
import { Vps2Host } from "./Host.ts";

const stackDirectory = resolve(
  fileURLToPath(new URL("../../stacks/vps2/pangolin", import.meta.url)),
);

/**
 * Compose owns the runtime dependency graph. Alchemy first publishes the
 * deterministic configuration, then adopts/reconciles the existing project.
 */
export const Pangolin = Effect.gen(function* () {
  const configuration = yield* ManagedDirectory("PangolinConfiguration", {
    sourceDirectory: resolve(stackDirectory, "config"),
    targetDirectory: Vps2Host.configRoot,
    deletePolicy: "retain",
  });

  const project = yield* ComposeProject("PangolinCompose", {
    projectName: Vps2Host.composeProject,
    composeFile: resolve(stackDirectory, "compose.yaml"),
    envFile: resolve(stackDirectory, ".env"),
    expectedServices: ["pangolin", "gerbil", "traefik"],
    configurationRevision: configuration.revision,
    deletePolicy: "retain",
  });

  return {
    project: project.projectName,
    services: project.services,
    configurationRevision: configuration.revision,
  };
});
