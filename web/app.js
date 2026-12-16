const workflowInput = document.querySelector("#workflow");
const designButton = document.querySelector("#design");
const designResult = document.querySelector("#design-result");
const simulateButton = document.querySelector("#simulate");
const executeButton = document.querySelector("#execute");
const approveButton = document.querySelector("#approve");
const statusNode = document.querySelector("#run-status");
const stepsNode = document.querySelector("#steps");
const eventsNode = document.querySelector("#events");
const approvalNode = document.querySelector("#approval");
const approvalLabel = document.querySelector("#approval-label");
const eventCount = document.querySelector("#event-count");
const toastNode = document.querySelector("#toast");
const inventoryNode = document.querySelector("#inventory");
const refreshInventoryButton = document.querySelector("#refresh-inventory");

let apiKey = "";
let activeRun = null;

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (apiKey) headers.set("Authorization", "Bearer " + apiKey);
  const response = await fetch(url, { ...options, headers });
  if (response.status === 401) toast("API key required or invalid. Set it with the API KEY control.");
  return response;
}
let approvalStep = null;

function toast(message) {
  toastNode.textContent = message;
  toastNode.classList.add("show");
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => toastNode.classList.remove("show"), 3200);
}

function setBusy(busy) {
  designButton.disabled = busy;
  simulateButton.disabled = busy;
  executeButton.disabled = busy;
  approveButton.disabled = busy;
}

function setStatus(status) {
  statusNode.textContent = status.replaceAll("_", " ").toUpperCase();
  statusNode.className = "status " + status;
}

function renderSteps(run) {
  stepsNode.className = "steps";
  stepsNode.replaceChildren();
  run.steps.forEach((step, index) => {
    const row = document.createElement("div");
    row.className = "step " + step.status;
    const indexNode = document.createElement("span");
    indexNode.className = "step-index";
    indexNode.textContent = String(index + 1).padStart(2, "0");
    const copy = document.createElement("div");
    const name = document.createElement("div");
    name.className = "step-name";
    name.textContent = step.step_id;
    const action = document.createElement("div");
    action.className = "step-action";
    const definition = run.workflow.steps.find((item) => item.id === step.step_id);
    action.textContent = definition ? definition.action : "unknown action";
    copy.append(name, action);
    const state = document.createElement("span");
    state.className = "step-state";
    state.textContent = step.status.replaceAll("_", " ");
    row.append(indexNode, copy, state);
    stepsNode.append(row);
  });
}

function renderEvents(events) {
  eventsNode.className = "events";
  eventsNode.replaceChildren();
  eventCount.textContent = events.length + " EVENTS";
  events.forEach((event) => {
    const row = document.createElement("div");
    row.className = "event";
    const mark = document.createElement("span");
    mark.className = "event-mark";
    const type = document.createElement("span");
    type.className = "event-type";
    type.textContent = event.type;
    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = new Date(event.created_at).toLocaleTimeString();
    const payload = document.createElement("span");
    payload.className = "event-payload";
    payload.textContent = JSON.stringify(event.payload);
    row.append(mark, type, time, payload);
    eventsNode.append(row);
  });
}

async function loadInventory() {
  const response = await apiFetch("/inventory");
  if (!response.ok) throw new Error("Could not load inventory.");
  const payload = await response.json();
  inventoryNode.replaceChildren();
  const entries = Object.entries(payload.items).sort(([left], [right]) => left.localeCompare(right));
  if (entries.length === 0) {
    inventoryNode.textContent = "No stock records.";
    return;
  }
  entries.forEach(([sku, quantity]) => {
    const row = document.createElement("div");
    row.className = "inventory-row";
    const name = document.createElement("span");
    name.textContent = sku;
    const value = document.createElement("strong");
    value.textContent = String(quantity);
    row.append(name, value);
    inventoryNode.append(row);
  });
}

async function refreshRun(runId) {
  const [runResponse, eventResponse] = await Promise.all([
    apiFetch("/runs/" + encodeURIComponent(runId)),
    apiFetch("/runs/" + encodeURIComponent(runId) + "/events"),
  ]);
  if (!runResponse.ok || !eventResponse.ok) throw new Error("Could not load run state.");
  const run = await runResponse.json();
  const events = await eventResponse.json();
  activeRun = run;
  setStatus(run.status);
  renderSteps(run);
  renderEvents(events);
  await loadInventory();
  const waiting = run.steps.find((step) => step.status === "awaiting_approval");
  approvalStep = waiting ? waiting.step_id : null;
  approvalNode.classList.toggle("hidden", !approvalStep);
  if (waiting) {
    approvalLabel.textContent = "Step “" + waiting.step_id + "” is paused until approval.";
  }
  return run;
}

async function startRun(mode) {
  let workflow;
  try {
    workflow = JSON.parse(workflowInput.value);
  } catch (error) {
    toast("Workflow JSON is invalid: " + error.message);
    return;
  }
  setBusy(true);
  try {
    const response = await apiFetch("/runs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ mode, workflow }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Run creation failed.");
    await refreshRun(payload.id);
    toast(mode === "simulate" ? "Simulation completed without invoking actions." : "Execution started.");
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

async function validateDesign() {
  let workflow;
  try {
    workflow = JSON.parse(workflowInput.value);
  } catch (error) {
    toast("Workflow JSON is invalid: " + error.message);
    return;
  }
  setBusy(true);
  try {
    const response = await apiFetch("/design/validate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(workflow),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Design validation failed.");
    designResult.textContent =
      "DESIGN VALID · " + payload.step_count + " STEPS · " + payload.execution_order.join(" → ");
    toast("Design valid. No run was created and no agent was invoked.");
  } catch (error) {
    designResult.textContent = "DESIGN INVALID · " + error.message;
    toast(error.message);
  } finally {
    setBusy(false);
  }
}

document.querySelector("#api-key").addEventListener("click", () => {
  const value = window.prompt("MIMIC API bearer key (kept in memory only):");
  if (value === null) return;
  apiKey = value.trim();
  toast(apiKey ? "API key set for this page session." : "API key cleared.");
  loadInventory().catch((error) => toast(error.message));
});

refreshInventoryButton.addEventListener("click", () => {
  loadInventory().catch((error) => toast(error.message));
});
loadInventory().catch((error) => toast(error.message));

designButton.addEventListener("click", validateDesign);
simulateButton.addEventListener("click", () => startRun("simulate"));
executeButton.addEventListener("click", () => startRun("execute"));
approveButton.addEventListener("click", async () => {
  if (!activeRun || !approvalStep) return;
  setBusy(true);
  try {
    const response = await apiFetch("/runs/" + encodeURIComponent(activeRun.id) + "/approve", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ step_id: approvalStep, approved_by: "workspace-operator" }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Approval failed.");
    await refreshRun(activeRun.id);
    toast("Approval recorded. Workflow resumed.");
  } catch (error) {
    toast(error.message);
  } finally {
    setBusy(false);
  }
});
