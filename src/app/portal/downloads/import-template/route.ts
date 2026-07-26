import { servePortalSchoolDownload } from "@/lib/server/portal-download";

export async function GET() {
  return servePortalSchoolDownload({
    filename: "flexschools-student-import-template.csv",
    permission: "school.imports.manage",
    suffix: "/student-imports/template",
  });
}
