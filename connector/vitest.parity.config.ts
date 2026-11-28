import { defineConfig } from "vitest/config";

// Only for npm run parity. Plain `vitest run` keeps its default *.test.ts pattern and skips this file.
export default defineConfig({ test: { include: ["test/parity.check.ts"] } });
