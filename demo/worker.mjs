// Python ayrı iş parçacığında çalışır ki hesap sürerken ekran donmasın.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const ready = (async () => {
  const files = await (await fetch("./files.json")).json();
  const py = await loadPyodide({ indexURL: new URL("./pyodide/", import.meta.url).href });
  await py.loadPackage(files.wheels.map(w => new URL("./wheels/" + w, import.meta.url).href), { messageCallback() {} });
  py.unpackArchive(await (await fetch("./app.zip")).arrayBuffer(), "zip", { extractDir: "/demo" });
  py.runPython("import sys; sys.path.insert(0, '/demo')");
  const runtime = py.pyimport("runtime");
  return { runtime, keys: JSON.parse(runtime.start()) };
})();
ready.then(r => postMessage({ keys: r.keys }), e => postMessage({ failed: String(e) }));

onmessage = async ({ data: { id, method, path, key, body } }) => {
  try {
    const { runtime } = await ready;
    postMessage({ id, ...JSON.parse(await runtime.call(method, path, key, body)) });
  } catch (e) {
    console.error(e);
    postMessage({ id, status: 500, body: "null" });
  }
};
