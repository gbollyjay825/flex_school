import { validateProductionPortalEnvironment } from "@/lib/server/env";
import {
  emitServerLog,
  serverErrorFields,
} from "@/lib/server/structured-logging";

export function validatePortalStartup(): void {
  try {
    validateProductionPortalEnvironment();
    emitServerLog("info", "startup_validated", { outcome: "ready" });
  } catch (error) {
    emitServerLog("error", "startup_validation_failed", {
      ...serverErrorFields(error),
      error_code: "invalid_runtime_configuration",
      outcome: "refused",
    });
    process.exit(1);
  }
}
