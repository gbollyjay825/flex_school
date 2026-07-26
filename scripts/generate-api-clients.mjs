import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

import { createClient } from "@hey-api/openapi-ts";

const repositoryRoot = resolve(import.meta.dirname, "..");
const schemaPath = resolve(repositoryRoot, "contracts/openapi.yaml");

if (!existsSync(schemaPath)) {
  throw new Error(
    "contracts/openapi.yaml is missing. Generate and validate the Django schema before generating clients.",
  );
}

const outputs = [
  resolve(repositoryRoot, "src/generated/django"),
  resolve(repositoryRoot, "admin/src/generated/django"),
];

for (const output of outputs) {
  await createClient({
    input: schemaPath,
    output,
  });
}

if (process.argv.includes("--check")) {
  const trackedPaths = [
    "contracts/openapi.yaml",
    "src/generated/django",
    "admin/src/generated/django",
  ];
  const diff = spawnSync(
    "git",
    ["diff", "--exit-code", "--", ...trackedPaths],
    { cwd: repositoryRoot, stdio: "inherit" },
  );
  if (diff.status !== 0) {
    throw new Error("The reviewed OpenAPI schema or generated clients have drifted.");
  }

  const untracked = spawnSync(
    "git",
    ["ls-files", "--others", "--exclude-standard", "--", ...trackedPaths],
    { cwd: repositoryRoot, encoding: "utf8" },
  );
  if (untracked.status !== 0) {
    throw new Error("Unable to inspect generated API client files.");
  }
  if (untracked.stdout.trim()) {
    throw new Error(
      `Generated API files are untracked:\n${untracked.stdout.trim()}`,
    );
  }
}
