import { parse } from "yaml";

const envPath = new URL("../stacks/vps2/pangolin/.env", import.meta.url);

try {
  await Deno.stat(envPath);
  throw new Error(".env already exists; refusing to overwrite it");
} catch (error) {
  if (!(error instanceof Deno.errors.NotFound)) {
    throw error;
  }
}

const temporaryDirectory = await Deno.makeTempDir({ prefix: "pangolin-config-" });
const temporaryConfig = `${temporaryDirectory}/config.yml`;

try {
  const copy = await new Deno.Command("docker", {
    args: [
      "--context",
      "vps2",
      "cp",
      "pangolin:/app/config/config.yml",
      temporaryConfig,
    ],
    stdout: "null",
    stderr: "inherit",
  }).output();
  if (!copy.success) {
    throw new Error(`docker cp exited with ${copy.code}`);
  }

  const config = parse(await Deno.readTextFile(temporaryConfig)) as {
    server?: { secret?: unknown };
  };
  const secret = config.server?.secret;
  if (typeof secret !== "string" || secret.length < 8) {
    throw new Error("The running Pangolin config did not contain a usable server.secret");
  }

  await Deno.writeTextFile(envPath, `PANGOLIN_SERVER_SECRET=${JSON.stringify(secret)}\n`, {
    mode: 0o600,
    createNew: true,
  });
  console.log("Imported the existing Pangolin server secret into the ignored stack .env");
} finally {
  await Deno.remove(temporaryDirectory, { recursive: true }).catch(() => undefined);
}
