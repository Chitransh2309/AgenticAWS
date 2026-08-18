async function main() {
  const statusEl = document.getElementById("status");
  try {
    const configRes = await fetch("config.json", { cache: "no-store" });
    const config = await configRes.json();

    if (!config.apiUrl) {
      statusEl.textContent = "config.json has no apiUrl set yet -- backend not wired up.";
      return;
    }

    const helloRes = await fetch(`${config.apiUrl.replace(/\/$/, "")}/api/hello`);
    const data = await helloRes.json();
    statusEl.textContent = `Backend says: "${data.message}" (at ${data.time})`;
    statusEl.className = "ok";
  } catch (err) {
    statusEl.textContent = `Could not reach backend: ${err.message}`;
    statusEl.className = "err";
  }
}

main();
