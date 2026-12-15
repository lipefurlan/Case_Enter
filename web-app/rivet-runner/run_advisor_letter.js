/**
 * Runs the Rivet graph (XP Advisor Letter.rivet-project) for one client.
 * The graph only receives the client_id. Its two HTTP Call nodes call the Python backend
 * (/api/rivet/facts and /api/rivet/check), so the backend must be running.
 *
 *   node run_advisor_letter.js albert-da-silva [backend_url] [out.json]
 *
 * Needs OPENAI_API_KEY in the environment (same key as web-app/backend/.env, never committed).
 */
import { loadProjectFromFile, runGraph } from "@ironclad/rivet-node";
import { writeFileSync } from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PROJECT_PATH = path.resolve(__dirname, "../../XP Advisor Letter.rivet-project");
const GRAPH_ID = "YvuUKw6GH7rKzoZvTtSTC";
const DEFAULT_BACKEND = "http://localhost:8000";

const [clientId = "albert-da-silva", backendUrl = DEFAULT_BACKEND, outPath] = process.argv.slice(2);

if (!process.env.OPENAI_API_KEY) {
  process.stderr.write("Error: OPENAI_API_KEY not set.\n");
  process.exit(1);
}

const t0 = Date.now();
const project = await loadProjectFromFile(PROJECT_PATH);
// The HTTP nodes point at localhost:8000; point them elsewhere if asked.
for (const node of project.graphs[GRAPH_ID].nodes) {
  if (node.type === "httpCall") node.data.url = node.data.url.replace(DEFAULT_BACKEND, backendUrl);
}
const outputs = await runGraph(project, {
  graph: GRAPH_ID,
  openAiKey: process.env.OPENAI_API_KEY,
  inputs: { client_id: { type: "string", value: clientId } },
});

const result = {
  client_id: clientId,
  seconds: Math.round((Date.now() - t0) / 100) / 10,
  letter: outputs.letter?.value ?? "",
  orders: JSON.parse(outputs.orders?.value || "{}"),
  alerts: outputs.alerts?.value ?? "",
};
const json = JSON.stringify(result, null, 2);
if (outPath) writeFileSync(outPath, json, "utf8");
else process.stdout.write(json + "\n");
