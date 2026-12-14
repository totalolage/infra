// Build a disposable Alchemy baseline from the PR base, never from production state.
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { Buffer } from "node:buffer";
import process from "node:process";

const base = process.argv[2];
if (!/^[a-f0-9]{40}$/.test(base)) throw Error("Expected base commit");
const dir = ".alchemy/state/InfraVps2/prod";
mkdirSync(".alchemy/state/InfraVps2", { recursive: true });
mkdirSync(dir);
const root = "stacks/vps2/pangolin";
const config = root + "/config";
const git = (...args) => execFileSync("git", args);
const read = (path) => git("show", base + ":" + path);
const digest = (value) => createHash("sha256").update(value).digest("hex");
const env = "PANGOLIN_SERVER_SECRET=validation-only\n";
writeFileSync(root + "/.env", env, { flag: "wx", mode: 0o600 });
const hash = createHash("sha256");
function visit(path) {
  const entries = git("ls-tree", "-z", base + ":" + path).toString().split("\0").filter(Boolean)
    .map((line) => line.split("\t"));
  for (const [meta, file] of entries.sort((a, b) => a[1].localeCompare(b[1]))) {
    const name = path + "/" + file;
    if (meta.startsWith("040000")) visit(name);
    else hash.update(name.slice(config.length + 1) + "\0").update(read(name)).update("\0");
  }
}
visit(config);
const revision = hash.digest("hex");
function save(id, type, props, attr, downstream = []) {
  writeFileSync(
    dir + "/" + id + ".json",
    JSON.stringify({
      status: "updated",
      fqn: id,
      logicalId: id,
      instanceId: "preview-" + id,
      resourceType: "Infra." + type,
      props: { ...props, deletePolicy: "retain" },
      attr,
      providerVersion: 0,
      bindings: [],
      downstream,
      removalPolicy: "destroy",
    }),
  );
}
const targetDirectory = "/home/admin/config";
save(
  "PangolinConfiguration",
  "ManagedDirectory",
  { sourceDirectory: resolve(config), targetDirectory },
  { revision, targetDirectory },
  ["PangolinCompose"],
);
for (const name of ["pangolin", "watchtower"]) {
  const main = name === "pangolin";
  const file = "stacks/vps2/" + name + "/compose.yaml";
  const common = { projectName: name, configurationRevision: main ? revision : "v1" };
  const expectedServices = main ? ["pangolin", "gerbil", "traefik"] : ["watchtower"];
  save(main ? "PangolinCompose" : "WatchtowerCompose", "ComposeProject", {
    ...common,
    composeFile: resolve(file),
    expectedServices,
    ...(main ? { envFile: resolve(root + "/.env") } : { takeOverContainers: ["watchtower"] }),
  }, {
    ...common,
    services: expectedServices.map((service) => ({ name: service, service, status: "running" })),
    composeRevision: digest(read(file)),
    environmentRevision: main ? digest(Buffer.from(env)) : undefined,
  });
}
