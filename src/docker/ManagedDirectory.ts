import { createHash } from "node:crypto";
import { readdir, readFile } from "node:fs/promises";
import { join, relative, resolve } from "node:path";

import { Resource } from "alchemy";
import { isResolved } from "alchemy/Diff";
import * as Docker from "alchemy/Docker";
import * as Provider from "alchemy/Provider";
import * as Effect from "effect/Effect";

export interface ManagedDirectoryProps {
  /** Directory on the deployment machine containing only Git-managed files. */
  sourceDirectory: string;
  /** Absolute directory on the Docker host that receives the managed files. */
  targetDirectory: string;
  /** Remote files are deliberately retained when the resource leaves the Stack. */
  deletePolicy: "retain";
}

export interface ManagedDirectoryAttributes {
  revision: string;
  targetDirectory: string;
}

export interface ManagedDirectory extends
  Resource<
    "Infra.ManagedDirectory",
    ManagedDirectoryProps,
    ManagedDirectoryAttributes
  > {}

export const ManagedDirectory = Resource<ManagedDirectory>("Infra.ManagedDirectory");

const helperImage = "busybox:1.37.0";

const listFiles = async (root: string, directory = root): Promise<string[]> => {
  const entries = await readdir(directory, { withFileTypes: true });
  const files = await Promise.all(
    entries
      .sort((left, right) => left.name.localeCompare(right.name))
      .map(async (entry) => {
        const path = join(directory, entry.name);
        return entry.isDirectory() ? await listFiles(root, path) : [relative(root, path)];
      }),
  );
  return files.flat();
};

const directoryRevision = (sourceDirectory: string) =>
  Effect.tryPromise(async () => {
    const root = resolve(sourceDirectory);
    const hash = createHash("sha256");
    for (const file of await listFiles(root)) {
      hash.update(file);
      hash.update("\0");
      hash.update(await readFile(join(root, file)));
      hash.update("\0");
    }
    return hash.digest("hex");
  });

export const ManagedDirectoryProvider = () =>
  Provider.effect(
    ManagedDirectory,
    Effect.gen(function* () {
      const docker = yield* Docker.Docker;

      const removeHelper = (name: string) =>
        docker.container.remove(name, true).pipe(
          Effect.catchReason("PlatformError", "NotFound", () => Effect.void),
        );
      const cleanupHelper = (name: string) => removeHelper(name).pipe(Effect.ignore);

      return ManagedDirectory.Provider.of({
        list: () => Effect.succeed([]),
        diff: Effect.fn(function* ({ news, output }) {
          if (!output || !isResolved(news)) return undefined;
          const revision = yield* directoryRevision(news.sourceDirectory);
          return revision === output.revision && news.targetDirectory === output.targetDirectory
            ? undefined
            : { action: "update" as const };
        }),
        reconcile: Effect.fn(function* ({ instanceId, news }) {
          const sourceDirectory = resolve(news.sourceDirectory);
          const revision = yield* directoryRevision(sourceDirectory);
          const helperName = `alchemy-managed-files-${instanceId}`
            .toLowerCase()
            .replaceAll(/[^a-z0-9_.-]/g, "-");

          yield* docker.image.pull(helperImage);
          yield* removeHelper(helperName);

          yield* docker.run([
            "container",
            "create",
            "--name",
            helperName,
            "--volume",
            `${news.targetDirectory}:/target`,
            helperImage,
            "sh",
            "-c",
            "cp -a /staging/. /target/",
          ]);

          yield* Effect.gen(function* () {
            yield* docker.run([
              "container",
              "cp",
              `${sourceDirectory}/.`,
              `${helperName}:/staging`,
            ]);
            yield* docker.run(["container", "start", "--attach", helperName]);
          }).pipe(Effect.ensuring(cleanupHelper(helperName)));

          return {
            revision,
            targetDirectory: news.targetDirectory,
          };
        }),
        delete: () => Effect.void,
      });
    }),
  );
