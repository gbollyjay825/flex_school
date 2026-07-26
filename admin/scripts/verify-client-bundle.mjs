import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";

const staticRoot = join(process.cwd(), ".next", "static");
const forbidden = [
  "FLEXSCHOOLS_API_BASE_URL",
  "AUTH0_CLIENT_SECRET",
  "AUTH0_SECRET",
  process.env.FLEXSCHOOLS_API_BASE_URL,
  process.env.AUTH0_CLIENT_SECRET,
  process.env.AUTH0_SECRET,
].filter((value) => typeof value === "string" && value.length >= 8);

async function filesBelow(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  return (await Promise.all(entries.map(async (entry) => {
    const path = join(directory, entry.name);
    return entry.isDirectory() ? filesBelow(path) : [path];
  }))).flat();
}

const files = await filesBelow(staticRoot);
for (const file of files.filter((path) => /\.(?:js|css|json|map)$/.test(path))) {
  const content = await readFile(file, "utf8");
  const leaked = forbidden.find((value) => content.includes(value));
  if (leaked) {
    throw new Error(`Server-only API configuration leaked into ${file}.`);
  }
}

console.log(`Verified ${files.length} static client assets: no server API origin or credential leak.`);
