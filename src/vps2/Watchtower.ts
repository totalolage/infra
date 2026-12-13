import * as Effect from "effect/Effect";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { ComposeProject } from "../docker/ComposeProject.ts";

const composeFile = resolve(
  fileURLToPath(new URL("../../stacks/vps2/watchtower/compose.yaml", import.meta.url)),
);

/** Host-level container update policy, independently lifecycle-managed from Pangolin. */
export const Watchtower = Effect.gen(function* () {
  const project = yield* ComposeProject("WatchtowerCompose", {
    projectName: "watchtower",
    composeFile,
    expectedServices: ["watchtower"],
    configurationRevision: "v1",
    takeOverContainers: ["watchtower"],
    deletePolicy: "retain",
  });

  return {
    project: project.projectName,
    services: project.services,
  };
});
