import { LocalCore } from "./core.js";
import { startServer, PORT } from "./server.js";

const core = new LocalCore();
const role = await startServer(core);
console.log(`Flow server running as ${role} on port ${PORT}`);

// Keep node alive indefinitely in event loop
setInterval(() => {}, 1000 * 60 * 60);

process.on("SIGINT", () => process.exit(0));
process.on("SIGTERM", () => process.exit(0));
