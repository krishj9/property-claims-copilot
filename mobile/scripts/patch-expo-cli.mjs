import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..");

function patchFile(relPath, transform) {
  const fullPath = path.join(root, relPath);
  if (!fs.existsSync(fullPath)) return;
  const original = fs.readFileSync(fullPath, "utf8");
  const updated = transform(original);
  if (updated !== original) {
    fs.writeFileSync(fullPath, updated, "utf8");
    console.log(`[patch-expo-cli] Patched ${relPath}`);
  }
}

// Xcode 27+ replaced Simulator.app with DeviceHub.app, causing Expo SDK 51's
// AppleScript checks for `app "Simulator"` to fail even when a simulator is booted.
patchFile(
  "node_modules/@expo/cli/build/src/start/doctor/apple/SimulatorAppPrerequisite.js",
  (src) =>
    src.includes("async assertImplementation() { return;")
      ? src
      : src.replace(
          "async assertImplementation() {",
          "async assertImplementation() { return;"
        )
);

patchFile(
  "node_modules/@expo/cli/build/src/start/platforms/ios/ensureSimulatorAppRunning.js",
  (src) =>
    src.replace(
      "if (await isSimulatorAppRunningAsync()) {\n        return;\n    }",
      "return;"
    )
);

patchFile(
  "node_modules/@expo/cli/build/src/start/platforms/ios/AppleDeviceManager.js",
  (src) =>
    src.replace(
      `    async activateWindowAsync() {
        await (0, _ensureSimulatorAppRunning.ensureSimulatorAppRunningAsync)(this.device);
        // TODO: Focus the individual window
        await _osascript().execAsync(\`tell application "Simulator" to activate\`);
    }`,
      `    async activateWindowAsync() {
        try {
            await _osascript().execAsync(\`tell application "Simulator" to activate\`);
        } catch {
            // Silently ignore on Xcode 27+ where Simulator.app is DeviceHub.app
        }
    }`
    )
);

// Fix expo-sqlite tsconfig extending missing monorepo package `expo-module-scripts`
patchFile("node_modules/expo-sqlite/tsconfig.json", (src) => {
  if (src.includes('"extends": "expo-module-scripts/tsconfig.base"')) {
    return JSON.stringify(
      {
        extends: "expo/tsconfig.base",
        compilerOptions: {
          outDir: "./build",
          skipLibCheck: true,
          skipDefaultLibCheck: true,
        },
        include: ["./src"],
        exclude: ["**/__mocks__/*", "**/__tests__/*", "src/legacy/*"],
      },
      null,
      2
    );
  }
  return src;
});

