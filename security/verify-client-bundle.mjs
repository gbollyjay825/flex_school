import { readdir, readFile, stat } from "node:fs/promises";
import { extname, join, resolve } from "node:path";

const staticRoot = resolve(process.argv[2] ?? ".next/static");
const scanExtensions = new Set([".css", ".js", ".json", ".map"]);
const forbidden = [
  "AUTH0_CLIENT_SECRET",
  "AUTH0_SECRET",
  "DJANGO_API_BASE_URL",
  "FLEXSCHOOLS_E2E_AUTH_BYPASS",
  "FLEXSCHOOLS_API_BASE_URL",
  "NEXT_PUBLIC_FLEXSCHOOLS_API_TOKEN",
  process.env.AUTH0_CLIENT_SECRET,
  process.env.AUTH0_SECRET,
  process.env.DJANGO_API_BASE_URL,
  process.env.FLEXSCHOOLS_API_BASE_URL,
].filter((value) => typeof value === "string" && value.length >= 8);

async function filesBelow(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  return (
    await Promise.all(
      entries.map(async (entry) => {
        const path = join(directory, entry.name);
        return entry.isDirectory() ? filesBelow(path) : [path];
      }),
    )
  ).flat();
}

if (!(await stat(staticRoot)).isDirectory()) {
  throw new Error(`Client asset directory does not exist: ${staticRoot}`);
}

const files = (await filesBelow(staticRoot)).filter((path) =>
  scanExtensions.has(extname(path)),
);
if (!files.length) {
  throw new Error(`No client assets were found below ${staticRoot}`);
}

for (const file of files) {
  const content = await readFile(file, "utf8");
  const leaked = forbidden.find((value) => content.includes(value));
  if (leaked) {
    throw new Error(`Server-only configuration leaked into ${file}`);
  }
}

console.log(
  `Verified ${files.length} portal client assets: no server-only API or credential values leaked.`,
);
