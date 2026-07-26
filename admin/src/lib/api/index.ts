import "server-only";

import type { AdminApi } from "./contract";
import { getHttpAdminApi } from "./http-adapter";

export async function getAdminApi(): Promise<AdminApi> {
  return getHttpAdminApi();
}
